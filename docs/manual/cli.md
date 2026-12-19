# Public CLI reference

[Manual index](README.md) · Source: scripts/sakerserver, src/main.rs and master/src/main.rs, supervisor.rs, php_ini_migration.rs. The shell launcher executes the appropriate native binary. Use package-local ./sakerserver until installed; no standalone saker-master alias. Help lists public commands; some older diagnostic usage strings still use internal names. Exit nonzero indicates failure; "requested" is not proof of activation. Inspect service logs and accepted marker.

## Runtime and configuration

```text
sakerserver --help
sakerserver run [APP [PORT [THREADS [INFLIGHT]]]]
sakerserver run --config PATH
sakerserver serve --config EDGE_TOML
sakerserver host --config MASTER_TOML
sakerserver version
sakerserver versions MASTER_TOML
sakerserver install MASTER_TOML RUNTIME_ID MANIFEST_TOML STORE_DIR SHA256
sakerserver package check MANIFEST_TOML SHA256
sakerserver config check PATH
sakerserver config inventory
sakerserver config defaults
sakerserver config validate EXACT_PHP_VERSION
sakerserver config capture OLD_DEFAULTS EDITED_INI NEW_OVERRIDES
sakerserver config plan full|overrides OLD_DEFAULTS SITE_INI TARGET_DEFAULTS TARGET_INVENTORY NEW_CANDIDATE [--locked-policy ADMIN_INI]
sakerserver config stage MASTER_TOML HOST TARGET_RUNTIME auto|OLD_DEFAULTS OVERRIDES auto|TARGET_DEFAULTS auto|TARGET_INVENTORY LOCKED_POLICY NEW_REVISION.toml
sakerserver config approve MASTER_TOML HOST REVISION.toml
```

run positional defaults applications/demo, port 8080, available CPU threads capped 128, max(128, threads*4) in-flight; use TOML for production-style config. config check checks worker schema and paths, not full site readiness. version shows embedded PHP version; versions lists local registry/committed identities, not remote releases. install/check require root protected package and independently trusted manifest SHA-256; installation publishes new local catalog revision, no network download implied. inventory/defaults output native INI registry and defaults. config validate reads restricted portable INI on stdin as non-root using the exact runtime version. capture derives stable overrides, plan writes a new candidate (no live activation), stage root-only writes protected site revision and receipt, approve validates and requests marker publication. The auto placeholders use verified registered defaults/inventory where available. Use the original defaults for legacy override capture. See [PHP configuration migration](../PHP-CONFIG-MIGRATION.md).

Example:

```sh
sakerserver config capture php85-original.ini site-edited.ini site-overrides.ini
sakerserver config validate 8.5.13 < site-overrides.ini
sudo sakerserver config stage /etc/sakerphp/master.toml shop.example.com php84 auto /etc/sakerphp/shop/overrides.ini auto auto /etc/sakerphp/shop/locked.ini site-v2.toml
sudo sakerserver config approve /etc/sakerphp/master.toml shop.example.com site-v2.toml
```

Illustrative protected paths; actual catalog must include target runtime, portable guard and deploy support.

## Extensions

```text
sakerserver extension install MASTER_TOML MANIFEST_TOML STORE_DIR SHA256
sakerserver extension import MASTER_TOML RUNTIME_ID MODULE VERSION SOURCE_SO STORE_DIR SHA256 [DEPENDENCY ...]
sakerserver extension inventory PHP_VERSION [NAME VERSION PATH ...]
```

Administrative import/install use approved root-owned inputs and live catalog, exact runtime ABI and checksum. Inventory runs embedded startup probe; do not run untrusted extension code. Module identity/version/dependencies checked. Change per-site selection in protected revision and deploy, not global PHP. See [EXTENSIONS](../EXTENSIONS.md).

## TLS

```text
sakerserver tls issue MASTER_TOML HOST EMAIL [--plan|--status|--dry-run|--renew|--certbot|--certbot-dry-run]
sakerserver tls renew-all MASTER_TOML [--plan|--status]
sakerserver tls rotate MASTER_TOML HOST FULLCHAIN_PEM PRIVATE_KEY_PEM TRUST_CA_PEM NEW_REVISION.toml
sakerserver tls reconcile MASTER_TOML HOST FULLCHAIN_PEM PRIVATE_KEY_PEM TRUST_CA_PEM
sakerserver tls challenge-serve CONFIG_TOML
```

Root-only issue/renew-all/rotate/reconcile. issue defaults native production, plan offline, dry-run staging never deploys, renew only due (candidate policy), certbot explicitly external. renew-all processes enrolled sites, reports aggregate failures and continues on individual failure. rotate validates and requests an explicit new revision, reconcile idempotently deploys newer validated leaf, initial pending supported. challenge-serve separate HTTP-01 responder. See [TLS guide](tls.md).

Internal diagnostic commands (not public stable CLI): phrunner check-sites --config PATH, phrunner mysql-proxy (experimental environment-controlled TCP mode), internal native handoff/worker flags. Do not use internal readiness flags as deployment controls. PHP functions saker_cache_clear() and saker_cache_purge(path) exist; CLI cache management, generic server stop/restart, panel API, signed remote install and automated failover are still planned. Use systemd and documented protected revision flow for current candidates.

### Offline renewal status (candidate)

`sakerserver tls renew-all MASTER_TOML --status` lists accepted certificate lifetime, effective enabled policy, estimated target (cached ARI or percent), pending state and persisted retry if present for enrolled sites, including disabled ones. Single site: `sakerserver tls issue MASTER_TOML HOST EMAIL --status`. Root-only, no CA or filesystem writes; pending/rejected deployment markers may produce an error rather than reporting a stale candidate. Does not prove live socket activation. Output uses Unix seconds. See [TLS guide](tls.md) for backoff and alerts. CI pending.

Automatic `--renew` / `renew-all` candidate reuses protected already-issued material after a publication failure at the next due retry. No new CLI flag; `SAKER_ACME_RECOVER_ISSUED` means local material selected, not activated. See [recovery](tls.md).

Native CA Retry-After candidate: offline production `--status` also prints CA-imposed deadline in Unix seconds when present. Native `tls issue` and `--dry-run` respect their respective production/staging holds. No new flags. See [TLS](tls.md).

### Manual-primary failover selector (phase 1 candidate)

`sakerserver tls failover MASTER_TOML HOST [--plan|--apply]` (root-only; default plan). Requires explicit site acme_fallback config and administrator-provisioned standby for switching. Plan validates without writing or CA access; apply requests protected publication only if needed. Reports SAKER_TLS_FAILOVER_STATUS with primary/standby expiration, prepare_due and chosen action; publication request is not activation. No timer/native standby issuance in this checkpoint. See [TLS](tls.md) and [configuration](configuration.md).

Phase 2 candidate: `sakerserver tls failover MASTER_TOML HOST --prepare` prepares a first native production standby when due, only if explicit standby paths are omitted and renewal enabled. Does not publish worker revision; use `--plan` / `--apply` separately. Existing valid standby reused; independent renewal and timer not yet implemented. See [TLS](tls.md).

Phase 3 candidate: `tls failover ... --prepare` also renews an existing native standby based on effective ARI/percent. `--plan` can report `refresh-standby` when a previous committed standby is active; `--apply` requests latest validated revision. No new flags. Timer integration pending.

### Scheduled failover (phase 4 candidate)

`sudo sakerserver tls failover-all MASTER_TOML [--plan|--status]`: default applies local switch/refresh/restore for all configured fallback sites; --plan and --status are read-only, equivalent selection reports, no CA access. Existing `tls renew-all` also prepares/renews managed native standby; plan/status include fallback plans. Explicit pre-provisioned standby omitted from hourly issuance. Aggregate nonzero if any site fails, other sites continue. See [TLS](tls.md) and deployment timer instructions. No new TOML settings.

### TLS notification delivery (candidate)

`sudo sakerserver tls notify MASTER_TOML [--status]`: absent tls_notifications prints disabled; status read-only reports pending/delivered counts and hook configured. Default processes up to 16 oldest pending via root-configured hook, retries failures on next invocation, nonzero for delivery errors; no CA or worker publication. Optional systemd example every five minutes. See TLS for event schema, at-least-once contract and limits.

## Process management (verified)

```text
sakerserver process [--state-dir PATH] list|save
sakerserver process [--state-dir PATH] start|update --site HOST --name NAME --cwd PATH [OPTIONS] -- EXECUTABLE [ARGS...]
sakerserver process [--state-dir PATH] start|stop|restart|status|delete --site HOST --name NAME
sakerserver process [--state-dir PATH] logs --site HOST --name NAME [--stderr] [--bytes N]
sakerserver process [--state-dir PATH] watch|events --site HOST --name NAME [--after SEQUENCE]
```

Root-only. See [Process Manager](process-manager.md) for complete options, persistence semantics, managed PHP CLI, resource limits and event protocol. No internal cron command.

### `tensekai reset`

Run as the non-root application source owner from the exact directory containing a writable regular `Madosho` with explicit `isekai=true`. The command requests normal observer staging and validation by updating only the declaration timestamp; it does not edit file contents or prove activation succeeded. See the deployment logs for confirmation, failure and rollback. A Classic or rewrite-only declaration, symlink, missing Madosho or wrong owner fails. The legacy `sakerserver reset` alias has the same behavior.

## Production virtual hosts

`tensekai vhost init|enable|disable|list|check|publish|restore CONFIG_DIR [ARG...]` performs root-only explicit site administration. See [configuration](configuration.md#production-virtual-host-inventory-candidate) for accepted layout and digest-based publication. The generated master configuration is not live until explicitly restarted; ordinary ISEKAI source deploy remains independent.
