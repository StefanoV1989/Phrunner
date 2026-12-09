# TLS, native ACME and certificate lifecycle

[Manual index](README.md) · [Historical implementation checkpoints](../TLS-ROTATION.md)

Public TLS/HTTP descriptor handoff and certificate rotation have green regression checkpoints, but final public security review and actual ACME CA lifecycle validation remain open. Configurable renewal policy/ARI passed offline CI 48242059889; retry/status candidate is under CI. Real CA/ARI interoperability remains open. Do not expose experimental deployments as production-ready.

## Manual certificates

Worker [server.tls] certificate and private_key point to protected PEM files outside app root. Standalone listens only loopback; public master controls exact SNI/Host routing and each satellite terminates TLS. In dual mode choose https-only or both; redirect_https on TLS-only site handles bodyless HTTP GET/HEAD. No automatic redirect on both. See [configuration](configuration.md). For administrator rotation:

```sh
sudo sakerphp tls rotate /etc/sakerphp/master.toml shop.example.com /root/certs/fullchain.pem /root/certs/key.pem /etc/ssl/certs/ca-certificates.crt site-cert-v2.toml
```

Absolute canonical protected root paths; source key private 0600, validate matching key, trust chain, hostname aliases and remaining validity. New immutable site-group-readable copy and revision, guarded publication and readiness; old certificate remains until successful generation change. Reconcile is idempotent on same leaf, requires later expiry for distinct leaf except initial pending mode. Rotate can intentionally replace with a shorter valid cert. Inspect accepted state; command success means publication requested.

## Let's Encrypt

Use dual public HTTP:80 / HTTPS:443, isolated runtime catalog, protected hot deploy, unique root-owned ACME webroot and valid public DNS aliases. Ensure external challenge reachability and CAA authorization. Create .well-known/acme-challenge under webroot with root-owned traversable nonwritable directories, token files 0644. Reserved GET challenge path before SakerFile/cache/PHP, validates token, no-store, no PHP fallback. HTTPS-only site challenge handled on shared HTTP ingress; dual application site handled per HTTP request including keepalive.

For first issuance without any certificate use site transport="both", initial_tls=true, acme_webroot, worker server.listen equal to HTTPS endpoint but omit server.tls. HTTP works, HTTPS rejects until validated certificate revision. Once active a certificate-free revision is rejected. See complete example in configuration.md. Do not use this mode for an application that cannot serve HTTP before TLS activation.

```sh
sudo sakerphp tls issue /etc/sakerphp/master.toml shop.example.com admin@example.com --plan
sudo sakerphp tls issue /etc/sakerphp/master.toml shop.example.com admin@example.com --dry-run
sudo sakerphp tls issue /etc/sakerphp/master.toml shop.example.com admin@example.com
```

Plan offline; dry-run contacts staging, never deploys; normal command requests production certificate for all aliases, agrees to CA terms. Native Rust instant-acme pinned 0.8.5, no Certbot required; system OpenSSL and CA bundle remain used for certificate validation. --certbot and --certbot-dry-run explicitly use separately installed Certbot. State is private mode 0700 per-lineage directory adjacent to deploy revisions; account files 0600 separated production/staging, bounded order, exclusive webroot lock, challenge cleanup, unique issued key/cert. Hard kill can leave token file requiring administrator cleanup. Never serve the private state directory. Failed issuance/activation does not overwrite accepted generation. Real CA issuance not yet verified in CI.

## Automatic renewal

acme_email on site enrolls ACME management; manual certs not enrolled by default. Administrator installs example sakerphp-acme-renew.service/.timer and enables timer after verifying paths:

```sh
sudo sakerphp tls renew-all /etc/sakerphp/master.toml --plan
sudo systemctl daemon-reload
sudo systemctl enable --now sakerphp-acme-renew.timer
sudo journalctl -u sakerphp-acme-renew.service
```

The timer unit files must first be copied into /etc/systemd/system, paths checked; installer automation is pending. renew-all checks enrolled sites, isolates per-site failure and reports aggregate exit status. Current policy candidate changes timer to hourly with jitter. Older verified checkpoint uses 30 days before expiry and twice-daily timer.

Candidate root policy, one-line inline TOML:

```toml
acme_renewal = { enabled = true, strategy = "ari", percent = 67 }
```

Optional site override:

```toml
acme_renewal = { enabled = true, strategy = "percent", percent = 75 }
```

Global off vetoes site on; default on for enrolled sites. percent is elapsed validity, 50–90, default 67. 75% of 90-day validity is 67.5 days after notBefore; 75% of 45 days is 33.75. Safety margin scales with actual validity. ARI for receipt-backed production leaves uses persisted randomized target and CA retry-after, replacement identifier; other certificates use fractional fallback. ARI failure uses cached schedule or percent. No guarantee of public CA success; verify DNS/CAA, system time, account state and journal, accepted revision and served cert. Durable retry and journal alerts are implemented in the next candidate below; outbound notification delivery remains pending.

## Planned — not valid configuration yet

Automatic Certificate Failover: explicit manual-primary + native ACME standby; prepare before expiry (proposed 14 days configurable), keep manual priority until needed, separate renewal and validation, restore valid manual replacement automatically by default. No plaintext downgrade, fail closed if neither valid. Future SakerPanel can manage global/site renewal and delegate scoped settings to authorized customers; no existing panel API/controls. No DNS-01/wildcards or full end-to-end CA tests yet. These items must be documented here with exact implemented parameters and CI before being called complete.

## Automatic retry and status (candidate)

When an automatic order is due, SakerPHP persists attempt state before the CA call, in root-only 0600 `renewal-attempt.json` inside the private lineage directory. The state is keyed by accepted leaf SHA-256 or `pending`. A crash or failure cannot reset the delay; successive attempts use 1, 2, 4, 8, 16, then 24 hours, with up to 15 minutes jitter capped at 24 hours. The hourly timer may observe the retry later. A different accepted leaf resets the sequence. Do not remove state to bypass CA limits. Explicit administrator issuance is separate. Issuance success records PublicationRequested, not verified deployment. Existing marker/readiness guards still apply. Corrupt or unsafe state fails closed. CA order-specific Retry-After is implemented in the following candidate; ARI refresh Retry-After remains separate. Automatic reuse is implemented by the following candidate; some failure cases still require manual reconciliation.

```sh
sudo sakerphp tls renew-all /etc/sakerphp/master.toml --status
sudo sakerphp tls issue /etc/sakerphp/master.toml shop.example.com admin@example.com --status
sudo journalctl -u sakerphp-acme-renew.service
```

Status is read-only/offline and reports accepted leaf validity, strategy estimate, pending and retry outcome (Unix seconds); it does not contact the CA or assert live socket state. Journal events: SAKER_ACME_ALERT with level pending, expired, critical (<=24h), warning (<=7 days), or renewal-failed; SAKER_ACME_RETRY_DEFERRED includes attempts and next retry; SAKER_ACME_PUBLICATION_REQUESTED marks successful request. Events may repeat on periodic checks; use system monitoring to deliver notifications. No email/webhook or panel notification delivery yet. Automatic failover still planned. Tests cover bounded backoff math, expiry levels and persisted interrupted order deferral without network; CI pending.

## Reuse after a failed certificate publication (candidate)

Automatic native orders persist a private `issued-recovery.json` receipt after storing the certificate/key and native leaf receipt, before asking the supervisor to publish. Receipt binds current accepted leaf (or pending first activation), master and worker configuration hashes and exact issued file hashes. At the next due retry, intact matching material is reused locally (`SAKER_ACME_RECOVER_ISSUED`) rather than creating another CA order. The existing key/chain/hostname/expiry checks and expected source under publication lock still apply. This is not a bypass of trust or readiness. Different accepted leaf means a new lifecycle; expired or <=5-minute-valid recovery material is not reused. Changed configuration with the same leaf, tampered or missing material requires administrator review; no automatic new order in that case. Keep lineage state root-private; do not edit receipts or delete backoff to force orders. If a marker is pending or rejected, restore the accepted marker as documented before retry. Explicit administrative `tls reconcile` can deploy independently verified issued material. The small interval before a durable receipt is written (e.g. crash before files reach disk) cannot be recovered automatically. No new CLI flags or TOML settings. Offline tests deliberately reject a self-signed recovered certificate under production CA trust and detect tampering; positive real CA lifecycle remains open. CI pending.

## CA-imposed retry deadlines (candidate)

Native ACME observes error response `Retry-After` before the library converts it into an error. Accept decimal delay seconds or HTTP-date; keep the latest valid deadline if several are present. HTTP 429 or 503 with no valid header imposes one hour. Store the deadline (Unix seconds) in protected 0600 `production-ca-retry.json` or `staging-ca-retry.json` within the site's lineage directory. CA deadlines can exceed 24h; do not cap them to local exponential retry. Both the local retry and applicable CA hold must allow a new order. Native manual issue/dry-run and ARI also respect their environment's hold. Local already-issued material can still be reconciled; a CA hold alone does not increase local retry count. No new user-facing settings. `sakerphp tls renew-all MASTER_TOML --status` prints `SAKER_ACME_CA_RETRY_STATUS ... until=... deferred=true|false` for production. Journal `SAKER_ACME_CA_RETRY_AFTER` / `SAKER_ACME_CA_RETRY_DEFERRED` indicate the hold. Do not delete state to bypass rate limits. Root-only state corruption fails closed. If persistence fails, the operation fails; investigate disk errors before retrying. Holds are per lineage and environment, not a global guarantee against shared CA limits; external Certbot retains its own behavior. Parser and offline protected-state tests added; actual CA HTTP error/transport tests and end-to-end issuance remain pending. No arbitrary CA URLs or changes to trust policy.
