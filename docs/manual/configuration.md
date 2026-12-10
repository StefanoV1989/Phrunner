# TOML configuration reference

[Manual index](README.md) · Sources: src/config.rs, master/src/supervisor.rs, master/src/cgroup.rs, master/src/observer.rs, master/src/acme_policy.rs, src/edge.rs. Unknown keys rejected by the current schemas. Use exact names; no speculative keys. Paths resolved relative to the containing config unless noted. Inline tables must be on one line in the currently used TOML parser.

## Worker / standalone TOML

| Key | Type and default | Rules |
|---|---|---|
| server | table, optional | Defaults below |
| server.listen | socket string, 127.0.0.1:8080 | Nonzero loopback for standalone; managed public endpoint matches master |
| server.php_threads | integer, available CPU count capped 128 (fallback 4) | 1–128; static-only does not start PHP threads |
| server.max_inflight | integer, max(128, threads*4) | threads–4096 |
| server.hosts | string array, [] | Up to 128 valid DNS/IPv4 names; managed explicit nonempty exact allowlist |
| server.tls | optional table | certificate + private_key required if present |
| server.tls.certificate | path | PEM, regular file outside application root |
| server.tls.private_key | path | PEM, regular file outside application root |
| server.tls.reject_expired | bool false | Opt-in reject new TLS handshakes outside loaded leaf validity, disables TLS resumption/early data (candidate) |
| application | required table | |
| application.root | required path | Existing private app directory |
| application.public | path, "public" | Resolved from app root; strict child directory |
| php | table, optional | |
| php.ini | path, "php.ini" | Required existing file outside app root when entrypoints exist |
| php.entrypoints | optional string array | Default /index.php if present, else []; up to 128 explicit normalized existing .php paths |
| php.forward_authorization | bool, true | Admin forwarding policy |
| php.runtime_id | optional string | Managed deploy revision runtime override; not runtime installer in standalone |
| php.extensions | string array, [] | Catalog module selection, max 128 unique lowercase names; managed only |
| php.required_extensions | string array, [] | Zend startup presence gate, max 128 unique lowercase names |
| php.locked_ini | string array, [] | Managed INI readback names, max 128, ASCII alnum/underscore/dot |
| php.persistent | bool, false | Experimental callback mode, single /index.php |
| php.persistent_bootstrap | optional path | Legacy separate private PHP bootstrap, relative to app root; conflicts with persistent=true |

Extension and locked lists require PHP entrypoints. Classic default supports normal PHP; persistent mode requires its adapter and private .phrunner-generation marker, see [PHP guide](php-databases.md). TLS settings for first pending managed ACME site differ: omit server.tls initially while server.listen remains primary HTTPS endpoint.

## Master / supervisor TOML

| Key | Type / default | Meaning |
|---|---|---|
| listen | required socket | Primary endpoint |
| http_listen | optional socket | Secondary HTTP, distinct port, public TLS primary required |
| tls | bool, false | Primary TLS |
| public_tls | bool, false | Opt-in public TLS descriptor handoff |
| public_http | bool, false | Opt-in public single HTTP handoff; incompatible with public_tls/tls |
| isolate_users | bool, false | Root-controlled distinct UID/GID workers |
| restart_workers | bool, false | Bounded supervised restart attempts |
| cgroup_parent | optional path | Dedicated delegated cgroup v2 directory, cpu/memory/pids controllers enabled |
| sites | required array of tables | 1–64 sites, <=256 hosts total |
| runtimes | map, {} | Runtime catalog |
| catalog_marker | optional path | Protected live catalog marker; isolated mode |
| acme_renewal | optional table | Candidate global policy; see below |

Single-listener mode omit site.transport. Dual-listener mode requires site.transport exactly http, https or both. Public handoff requires isolated cgroups, catalog runtime and hot deploy for every site; privileged listener port must be 80 for HTTP or 443 for HTTPS, nonprivileged test ports permitted. ACME scheduling/issuance specifically requires standard ports 80 and 443.

### Each [[sites]]

| Key | Type / default | Rules |
|---|---|---|
| hosts | required string array | 1–128 exact names, globally unique case-insensitively |
| transport | optional string | http / https / both in dual mode only |
| runtime | path, absent by default | Direct executable; mutually exclusive with runtime_id |
| runtime_id | optional string | Registered runtime, required for public handoff |
| config | required path | Existing worker TOML; deploy marker selects accepted revision |
| uid, gid | optional integers | Required isolated mode, distinct per site, >=1000, not 65534 or u32::MAX |
| env | string map, {} | Admin-controlled PHRUNNER_ variables only; internal handoff flags reserved |
| limits | optional table | Required with cgroup_parent |
| deploy | optional table | Protected hot-deploy marker and resource reserve |
| persist_sakerfile | bool, false | Durable protected rules, isolated cgroups required |
| validate_portable_ini | bool, false | Managed portable INI guard, isolated catalog site |
| redirect_https | bool, false | TLS-only site dual HTTP policy; not both |
| acme_webroot | optional absolute path | Unique protected challenge root with .well-known/acme-challenge |
| initial_tls | bool, false | Dual both + ACME root; permits first revision without TLS; no downgrade after activation |
| acme_email | optional string | Enroll managed ACME; standard ports, catalog/deploy required |
| acme_renewal | optional table | Candidate per-site overrides; no enrollment by itself |

Resource limits [sites.limits]: `cpu_millis` 10–128000 (1000 ≈ one logical CPU quota); `memory_mib` 64–1048576; `pids_max` 16–4096. All required if limits configured. [sites.deploy]: required `marker` path, `generation_memory_mib` 64 to half site memory and `generation_pids_max` 16 to half site PID budget. Reserve permits simultaneous active and candidate generations. Root-owned protected directory, root-private marker containing only local .toml basename, immutable revisions. Never re-use an old revision filename with changed contents. Master keeps .MARKER.last-good. Site config/private key mode 0640 root:site-group is a suitable convention; root master and marker 0600. Protected parent directories must not be group/world writable.

### Runtime catalog and packages

```toml
[runtimes.php85]
binary = "/opt/sakerphp/runtimes/8.5.13/runtime"
php_version = "8.5.13"
```

Each runtime requires binary and exact php_version, optional package table (manifest absolute path, sha256 trusted lowercase hex digest) and extensions map. Package manifest keys: schema=1, php_version, architecture, binary_sha256, defaults_sha256; adjacent files runtime and defaults.ini. Verify trusted digest independently; hash is not a signature. Each [runtimes.ID.extensions.NAME] requires path, version, sha256; requires defaults to [] module dependencies. Extension paths are protected approved .so files, dependency closure checked, no arbitrary tenant loading. Live catalog revisions retain previous identities and use root-private marker, structure [runtimes.ID] as above. See [CLI](cli.md), [extensions](../EXTENSIONS.md), [runtime architecture](../MULTI-PHP.md).

### ACME renewal policy (candidate under CI)

```toml
acme_renewal = { enabled = true, strategy = "ari", percent = 67 }
```

At root or inside [[sites]] before its child tables. enabled defaults true at both levels, effective global AND site; global false vetoes site true. strategy = "ari" (default) or "percent"; site overrides global. percent = integer 50–90, default 67 of elapsed certificate lifetime, site overrides global. Only acme_email enrolled sites are included in periodic renewal. Explicit administrator issuance remains available; no automatic enrollment of manual certs. [TLS guide](tls.md).

### Full dual public candidate example

Not an install script. Create/protect all paths, cgroups, users, markers and actual DNS first; run in a test environment. Master TOML:

```toml
listen = "0.0.0.0:443"
http_listen = "0.0.0.0:80"
tls = true
public_tls = true
isolate_users = true
restart_workers = true
cgroup_parent = "/sys/fs/cgroup/sakerphp"
acme_renewal = { enabled = true, strategy = "ari", percent = 67 }

[runtimes.php85]
binary = "/opt/sakerphp/runtimes/8.5.13/runtime"
php_version = "8.5.13"

[[sites]]
hosts = ["shop.example.com"]
transport = "both"
initial_tls = true
runtime_id = "php85"
config = "/etc/sakerphp/shop/site-v1.toml"
uid = 12001
gid = 12001
persist_sakerfile = true
acme_webroot = "/var/lib/sakerphp/acme/shop"
acme_email = "admin@example.com"
acme_renewal = { strategy = "percent", percent = 75 }

[sites.limits]
cpu_millis = 2000
memory_mib = 1024
pids_max = 128

[sites.deploy]
marker = "/etc/sakerphp/shop/active.marker"
generation_memory_mib = 512
generation_pids_max = 64
```

First worker TOML site-v1.toml:

```toml
[server]
listen = "0.0.0.0:443"
hosts = ["shop.example.com"]
php_threads = 4
max_inflight = 128

[application]
root = "/srv/sites/shop"
public = "public"

[php]
ini = "/etc/sakerphp/shop/php.ini"
entrypoints = ["/index.php"]
```

Marker contains site-v1.toml. Omit server.tls only for explicit initial_tls pending mode. After issuance reconcile publishes TLS fields and a new immutable revision. Manual TLS site: remove initial_tls and acme_email, add [server.tls] to worker, set transport="https" and optionally redirect_https=true on site. Keep challenge root only when ACME is actually required. No manual-certificate fallback setting exists yet. For an HTTP-only site under dual master use transport="http", worker listen matching port 80, no TLS/redirect/ACME.

## Legacy buffered edge TOML

Used by sakerphp serve, not host. `listen` required loopback socket; `max_inflight` default 128, 1–4096; `max_buffered_mib` default 512, 24–4096; optional [tls] certificate/private_key; [[sites]] hosts array, upstream loopback socket. Max 256 sites. Example in deployment/phrunner-edge.toml. SIGHUP reloads host routes only. No WebSockets/SSE/CONNECT. 8 MiB request/16 MiB response budget; each request reserves 24 MiB. Separate from descriptor-handoff supervisor.

## Standalone ACME challenge responder

sakerphp tls challenge-serve uses separate TOML: required listen socket, [hosts] hostname-to-protected-webroot map, optional public_http=false and redirect_https=false. Dedicated reserved HTTP-01 path only; prefer unified ingress for ordinary hosting. See [TLS reference](../TLS-ROTATION.md).

Database environment settings are listed in [PHP and databases](php-databases.md); internal PHRUNNER_HANDOFF*, PUBLIC_*_HANDOFF, DUAL_* and other reserved startup flags are not operator parameters. Never set them to bypass security. Future failover, compression, access policy and process-manager config must be added here only when implemented.

### Renewal retry/status candidate

No new TOML keys in this checkpoint. Retry delays and expiry journal thresholds are fixed as described in [TLS](tls.md), subject to the effective automatic-renewal policy. Offline `--status` does not mutate config/state. Future alert delivery and configurable retry settings, if added, must be documented here with exact keys and defaults.

Issued-material recovery candidate adds no user-facing TOML keys; protected internal receipt state is managed by the ACME client. See [TLS guide](tls.md) for validation and recovery constraints.

Native CA Retry-After candidate adds no TOML keys; per-lineage production and staging CA-imposed deadlines are protected internal state, separate from the local retry interval and ARI polling. See [TLS](tls.md).

### Manual-primary failover (phase 1 candidate)

Optional `[sites.acme_fallback]` table; absent means disabled. Requires isolated dual public TLS:443/HTTP:80 site with catalog and deploy marker, protected unique ACME webroot, DNS aliases, no `initial_tls` or ordinary `acme_email`. Place table after site-level keys and before/alongside `[sites.deploy]` and `[sites.limits]`. Current fields:

| Key | Type/default | Meaning |
|---|---|---|
| email | required string | ACME contact reserved for native standby issuance |
| primary_certificate | required absolute path | Immutable protected manual fullchain |
| primary_private_key | required absolute path | Root-private matching key |
| standby_certificate | optional absolute path | Administrator-provisioned standby PEM in this phase |
| standby_private_key | optional absolute path | Required together with standby_certificate; separate private key |
| trust_ca | optional absolute path | Admin-approved trust bundle for both pre-provisioned pairs; default system CA bundle |
| prepare_days | integer 14 | 1–30 days before primary expires; reports preparation due, does not issue yet |
| activation_margin_minutes | integer 75 | 5–1440, cannot exceed preparation lead time; advance switching window |
| auto_restore | bool true | Restore valid configured primary while standby is active; if standby unusable and primary valid, restore even if false |

All paths root-owned, canonical, non-symlink and protected; private keys root-only. Keep paths immutable, upload new cert/key under new names and change root config explicitly. See [TLS](tls.md) for phase limitations, selection and CLI. No native standby emission or automatic timer yet.

Phase 2 candidate: omit both standby paths for native standby management; `email` becomes native contact, `prepare_days` gates first `--prepare`, and global/site `acme_renewal.enabled` vetoes preparation. Native standby always uses system trust regardless of `trust_ca` for manual pairs. No new TOML fields; explicit standby paths remain supported. Independent renewal/timer pending.

Phase 3 candidate: existing `acme_renewal.strategy` and `percent` now apply to native standby leaf lifetime (not manual primary); enabled veto remains. No additional TOML keys. See [TLS](tls.md).

Phase 4 candidate: presence of acme_fallback enables local automatic selection when separate failover timer installed. Existing global/site acme_renewal.enabled gates native standby preparation/renewal, not local selection. Omit fallback table to disable local selection after reconciling active certificate. No new fields; default 75-minute margin and five-minute example selector cadence are best-effort (same-site locks, many sites). See TLS.

Optional worker `[server.tls] reject_expired = true` (candidate) applies only to worker TLS, including direct and managed dual transport; default false preserves prior behavior. Boolean only; absent TLS table is still required for initial pending mode. Change via approved immutable worker revision/hot deploy or restart; certificate rotation preserves existing setting. Strict guard uses leaf interval and system clock at certificate resolution, disables TLS resumption and early data; no per-request check, no forced termination of established sessions. Does not configure legacy edge or replace chain/revocation policy. See TLS.

### TLS notifications (candidate)

Optional top-level `[tls_notifications]` table (absent disables). `directory` required absolute canonical path to dedicated pre-created root-owned 0700 directory with root-owned non-group/world-writable ancestors. `hook` optional absolute canonical root-owned executable, no setuid/setgid or group/world write; all ancestors protected. Use one dedicated directory per master. Omit hook to queue without delivery. Read by root administrative commands each invocation, no worker restart required, no tenant delegation. Queue errors logged without blocking certificate operations. See TLS and deployment README for limits and hook contract.

## Static HTTP options — verified

| Worker key | Type / default | Valid range and effect |
|---|---|---|
| static.cache_max_age | integer, 0 | 0–31536000 seconds; non-HTML approved assets, HTML always revalidates |
| static.max_file_mib | integer, 1024 | 1–16384 MiB; source and chosen sidecar cap |
| static.stream_timeout_seconds | integer, 900 | 30–3600 seconds; checked on stream demand and read |
| static.gzip | boolean, false | Enable gzip negotiation for eligible static files |
| static.brotli | boolean, false | Enable Brotli negotiation for eligible static files |
| static.precompressed | boolean, true | Prefer eligible fresh sibling .gz/.br for enabled encodings |
| static.index_files | string array, ["index.html"] | 0–16 unique safe HTML basenames (.html/.htm), ordered; empty disables static index |
| static.directory_redirect | boolean, false | GET/HEAD slash redirect for real directories, not rewritten requests |
| static.directory_listing_prefixes | string array, [] | Up to 32 unique canonical ASCII slash-terminated URL prefixes; PHP-free sites only |
| static.spa_prefixes | string array, [] | Up to 32 unique canonical ASCII slash-terminated URL prefixes; PHP-free sites only |
| static.spa_index | string, "/index.html" | Canonical public HTML path |
| static.mime_types | table, {} | Up to 64 new extensions (lowercase alphanumeric, 1–24 characters), lowercase type/subtype <=127 characters; no parameters or built-in overrides |

See [Static HTTP](static-http.md) for exact precedence, examples, limitations, verification and rollback. Verified development candidate [72ac727](https://github.com/StefanoV1989/Phrunner/commit/72ac727f1009447b08ce58e02f03d8a21c56ffcd), [full CI and performance gate](https://github.com/StefanoV1989/Phrunner/actions/runs/48510100156), [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48510100197). All three static integration suites passed. [Raw benchmark data](https://github.com/StefanoV1989/Phrunner/actions/runs/48510100156/artifacts/16386062655). This verifies the automated macroarea, not production readiness or dedicated compression throughput.

## HTTP access batch A — IP policy, trusted identity and request rate (candidate)

Worker `[access]` optional: `allow`, `deny`, `trusted_proxies` arrays of up to 256 IPv4/IPv6 addresses or canonical network CIDRs each, default empty; deny wins, nonempty allow requires match, empty allow otherwise permits. IPv4-mapped peers normalized; use IPv4 range notation; zero-prefix allowed for ACLs but not trusted proxies. `forwarded` enum `off` (default), `x_forwarded_for`, `cloudflare`; non-off and nonempty trusted_proxies require each other. Only actual trusted socket peers may supply one consolidated header; XFF bounded to 2048 bytes/32 plain IPs, walk right to left stopping at first untrusted hop; all-trusted/missing/malformed/duplicated/Connection-nominated rejected 400. Cloudflare mode trusts only configured direct peers and one plain CF-Connecting-IP; operators must keep CIDRs current and restrict origin ingress, no automatic provider trust. Untrusted claims ignored. Real transport remains scheme authority (forwarded scheme not implemented yet). Active policy sets PHP REMOTE_ADDR to effective client, REMOTE_PORT=0 for forwarded identity, suppresses raw identity/forwarding headers from CGI; when no policy is configured the existing legacy CGI header behavior remains, never used by Saker for access decisions. Existing ACME HTTP-01 reserved responder intentionally exempt from site access policy. Access runs before SakerFile, static, cache, PHP, 403/400 no-store. Optional `[access.rate]` per site per effective IP token bucket `requests_per_second` and `burst` required integers 1..100000; `max_clients` default 16384, 64..262144 divisible by 64. 64 randomized shards, fixed per-shard capacity, idle cleanup at capacity once/sec after max(60s, burst/rate); full or contended shard returns 503 rather than evict active client/bypass; exhausted bucket 429 Retry-After:1, no-store. No queue or external service. Limits are process-generation-local, reset on restart, not distributed or aggregate across overlapping revisions. No lock/clock/map on disabled path. Site-wide only; later path-specific rules, actual TCP limits, concurrent HTTP streams, trusted scheme, Basic Auth, headers, errors, hotlink and bandwidth remain pending. Config restart/approved worker revision. Added unit and integration tests; ordinary push, native checkpoint not yet run.


## HTTP access batch B — TCP admission (candidate)

Optional `[access.connections]` with required integer `max_total` 1..65536, `max_per_ip` integer 0..max_total default 0 (off). Bounds actual accepted TCP sockets per site process/generation, not HTTP requests; shared across dual HTTP/HTTPS ports, actual socket peer IP (not forwarded identity), IPv4-mapped normalized. A lease follows socket through TLS handshake, keepalive and HTTP/2; release on failure/close. Global semaphore and optional 64 sharded active-IP maps bounded by active socket count, no queue; overload/contended shard closes new socket before HTTP/TLS handshake (not HTTP 429). TCP limit does not replace existing max_inflight PHP/static admission; HTTP/2 stream-specific policy and bandwidth remain separate. Managed handoff limit applies after master classification/descriptor transfer, before worker TLS; master classifier retains its existing bound, not a host-wide connection quota. Direct HTTP uses limited listener only when configured; direct TLS configured path uses bounded native handshake listener (128 pending, 5s) with same Rustls cert/expiry and ALPN H1/H2, while disabled path keeps existing axum-server. Across old/new generations limits are independent; no shared global quota or proxy-identity per TCP connection. Config restart/revision. Tests include direct HTTP/TLS keepalive and handshake lease, unit mapped IPv4 and global exhaustion; managed handoff tests existing, explicit enabled-policy managed coverage still required. Batch A/B checkpoint requested, no benchmark until macroarea closure. Trusted scheme, stream limits, Basic Auth and response policies remain.

```toml
[access.connections]
max_total = 1024
max_per_ip = 32
```


## Access batch C — Basic Authentication, concurrent HTTP admission and trusted scheme (candidate)

A/B exact commit `dc29e94af420fafd5d85961721fa507f13919187` passed [full checkpoint](https://github.com/StefanoV1989/Phrunner/actions/runs/48515960804) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48515960793); paired benchmark intentionally skipped. C adds administrator-owned optional `[access.basic_auth]`: `realm` 1..128 printable ASCII except quote/backslash; `max_verifications` 1..16 default 4; `[access.basic_auth.users]` 1..128 ASCII usernames 1..128 no colon/space, values fixed Argon2id PHC v19 m=19456,t=2,p=1, 32-byte output and >=16-character encoded salt. Generate offline, never put plaintext in TOML; protect config as administrator-owned, site group readable only where necessary. HTTPS actual transport required (403 without challenge on HTTP); forwarded scheme never authorizes Basic. All site routes, before cache/rewrite/PHP; reserved ACME challenge excepted. 401 with WWW-Authenticate on missing/wrong credentials, 400 duplicate/nominated authorization, 503 saturated verification. Blocking pool with semaphore; unknown user performs dummy verification, no credential logging, consume Authorization instead of forwarding to PHP. Disable internal response cache and enforce private,no-store on authenticated responses. No path-specific Basic yet (site-wide avoids rewrite bypass). `[access.requests]` max_total 1..65536, max_per_ip 0..max_total default 0; site-generation active HTTP request admission including H2 streams, per effective client IP; 429/no-store/Retry-After 1 if full, lease through response body polling/drop; not an H2 SETTINGS per-connection cap, nor a guarantee that kernel socket buffers are drained; PHP work still governed by native admission after disconnect. `[access] forwarded_scheme` bool false; requires configured trusted identity mode, reads one strict X-Forwarded-Proto http/https only from trusted peers with validated identity, malformed/missing/duplicate/nominated 400. Effective scheme for PHP HTTPS/REQUEST_SCHEME and cache separation, not TLS or Basic Auth authority. Proxy must overwrite scheme, operator must protect proxy-origin path. No raw forwarding in PHP with active identity policy. New dependencies argon2/base64/http-body, tests added. Ordinary push only, no native test/benchmark yet for C. Actual H2 per-connection settings and enabled managed TCP coverage remain, as do scoped policies, headers, error pages, hotlink and bandwidth.


## Access batch D — administrator response headers and error pages (candidate)

Optional top-level `[response.headers]` static header map and `[[response.routes]]` with canonical slash-terminated prefix and `[response.routes.headers]`. Up to 32 headers per map, 32 route prefixes, 4096 bytes per value; names case-insensitive, duplicate rejected. Apply site defaults then matching original normalized URL prefixes shortest-to-longest. Restricted security header/CORS allowlist, static CORS origin exact HTTP(S) origin or *, no credential enablement, no automatic preflight; HSTS only on actual TLS, nosniff cannot be disabled. Framing/hop-by-hop/Set-Cookie/identity/arbitrary fields rejected. Cache-Control only no-store or private, no-store and cannot replace existing no-store. Application cache stores original response before decoration; no authorization change. `[response.errors]` maps status string 403/404/405/406/413/429/500/502/503/504 to administrator-protected UTF-8 HTML file (relative to config directory, outside application root, regular 1..65536 bytes, not group/world writable, owner root or worker effective uid). Load once at startup, no PHP or runtime file lookup, preserve original status and relevant headers e.g. Retry-After, correct HEAD content length, no-store/nosniff/default restrictive CSP. Do not replace PHP-generated responses or cached PHP responses; unknown host and reserved ACME responder not decorated. Operator may set CSP for its custom page via custom headers. Restart/approved revision. Test fixtures added; C/D not yet native-verified. No final benchmark until hotlink/bandwidth and remaining coverage complete. Final manual consolidation after macroarea gate mandatory.


## Access batch E — hotlink policy and per-response bandwidth pacing (candidate)

Optional `[access.hotlink]`: `prefixes` 1..32 unique canonical ASCII slash-terminated paths, `allowed_hosts` 1..128 exact DNS/IPv4 names (case-insensitive, no wildcard, ports ignored), `allow_missing` boolean false. Apply to matching original normalized path and rewritten path; reject missing unless explicitly allowed, malformed/duplicate/connection-nominated Referer or non-HTTP(S)/unlisted hosts with 403/no-store. Header is forgeable and privacy tools may remove it. Not authorization, not intended to protect sensitive content or arbitrary internal targets. Optional `[access.bandwidth] bytes_per_second` integer 1024..1073741824, per response body only, including static/PHP responses and custom error templates, no header-byte accounting. Pace actual encoded body bytes on demand, at most 16KiB or 0.1s quantum, no queue, no unbounded credit, preserve body length, trailers and HEAD semantics. First quantum immediate; timer is not an exact network bandwidth guarantee, kernel buffering and scheduling apply. Not aggregate per-IP/site bandwidth; independent simultaneous streams multiply allowance. Existing stream timeouts/admission still apply; choose rate consistent with large-file deadline. Both off unless configured; reserved ACME/unknown-host response unaffected. Restart/approved revision. C–E submitted to one functional checkpoint, no closing benchmark: actual HTTP/2 per-connection SETTINGS cap, enabled managed TCP coverage, Basic Auth PHP/cache/dual tests, default branded server errors and potential scoped security rules still require review/testing. Final documentation closure mandatory. Custom Cache-Control in D tightened to `no-store` or `private, no-store` only (not no-cache). No claim of verified performance.


## Access batches C–E verified; batch F HTTP/2 SETTINGS (candidate)

Exact C–E commit `f3c86f818d7b606f486c643bfa69773389e96552` passed [full functional/security/compatibility checkpoint](https://github.com/StefanoV1989/Phrunner/actions/runs/48518150044) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48518150011); logs confirm SAKER_HTTP_ACCESS_EXTENDED_OK, SAKER_RESPONSE_POLICY_OK and SAKER_HOTLINK_BANDWIDTH_OK, plus all unit tests. Benchmark intentionally skipped. Batch F optional worker `[server] http2_max_streams` integer 1..1024; omitted retains original Axum/axum-server behavior. Explicit value configures native HTTP/2 SETTINGS_MAX_CONCURRENT_STREAMS per connection across direct and managed HTTP/TLS/dual ingress, including h2 prior knowledge where supported. Separate from site/IP active request limits, not a quota on total lifetime requests. Configured serving path uses Hyper auto H1/H2, bounded 4096 connection tasks per worker, 30s H1 header read timeout and graceful draining up to 30s; existing TCP admission, handshake timeouts, Host/SNI and ACME remain. Direct TLS with this option uses bounded native TLS listener. Changes via restart/approved worker revision. No performance claim until final gate. Further tests and branded errors follow in same macroarea before final benchmark.


## Access batch G — branded browser errors and policy integration hardening (candidate)

Default server-generated errors (400,401,403,404,405,408,413,429,500,502,503,504) use a self-contained HTML page with the existing approved unchanged Saker falcon mark when the request explicitly accepts text/html, without reflected URL, stack trace or version. Non-browser/default requests retain existing text/empty behavior. Preserve status and protocol headers (WWW-Authenticate, Retry-After, Allow), HEAD length, no-store/nosniff/CSP and no-referrer; no change to reserved ACME, malformed/unknown host or PHP-generated errors, configured custom HTML takes priority. Third-party PHP logo not bundled pending asset/license review; neutral Saker PHP branding. HTTP request lease now follows final decorated/paced response, not an intermediate body. Matched hotlink original/rewritten successful static/PHP responses now private,no-store and bypass internal cache to avoid shared-cache bypass. HTTP/2 cap tests read actual SETTINGS over ALPN on direct TLS and managed handoff; existing managed TLS test exercises TCP cap configured for one site and H1/H2 isolation. More explicit PHP authentication/cache and managed dual transport admission tests follow before final benchmark. Candidate code; no CI requested on F/G ordinary pushes.


## Access batch H — integrated security tests and macroarea performance gate (candidate)

Full C–E CI green, F–H final candidate adds opt-in HTTP/2 SETTINGS, browser error branding and end-to-end coverage. Direct TLS test checks actual advertised stream limit, PHP Basic Auth before cache (authorization stripped, no Age, unique nonces, no-store, unauthorized access rejected), PHP JSON 404 preserved despite configured custom 404 and HTML Accept, concurrent PHP request rejection/recovery. Managed TLS and isolated public dual tests check wire SETTINGS, shared HTTP/HTTPS TCP cap, release and unaffected other site. Built-in server errors preserve text for non-HTML requests and add no-store/Vary: Accept; browser errors retain status/protocol headers. Request leases survive final response decoration and pacing. PHP official logo omitted pending asset/license review; Saker mark used unchanged. Per-site access and auth, route-scoped headers/hotlink; aggregate bandwidth not claimed. Remaining release-level operational, stress, enabled-feature performance and security audit explicitly separate. This commit requests full functional/security/compatibility + immutable baseline `[benchmark]` once for this macroarea. Do not mark complete before both Actions and paired screen green and mandatory post-benchmark manual sign-off. No production readiness claim.
