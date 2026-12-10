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

## HTTP access, response and resource limits — verified

| Worker key | Type / default | Scope and valid values |
|---|---|---|
| access.allow, access.deny | string arrays, [] | Up to 256 canonical IPv4/IPv6 CIDRs or addresses each; deny wins |
| access.trusted_proxies | string array, [] | Up to 256 CIDRs/addresses, no /0 |
| access.forwarded | enum, off | off, x_forwarded_for, cloudflare; non-off requires trusted proxies |
| access.forwarded_scheme | bool, false | Requires trusted identity mode |
| access.rate.requests_per_second | integer, required in table | 1–100000, per effective IP |
| access.rate.burst | integer, required in table | 1–100000 |
| access.rate.max_clients | integer, 16384 | 64–262144, multiple of 64 |
| access.connections.max_total | integer, required in table | 1–65536 live TCP sockets per generation |
| access.connections.max_per_ip | integer, 0 | 0–max_total; 0 disables per-socket-peer limit |
| access.requests.max_total | integer, required in table | 1–65536 active HTTP requests per generation |
| access.requests.max_per_ip | integer, 0 | 0–max_total; per effective client IP |
| server.http2_max_streams | optional integer, omitted | 1–1024 concurrent streams per connection |
| access.basic_auth.realm | string, required | 1–128 printable ASCII, excluding quote and backslash |
| access.basic_auth.max_verifications | integer, 4 | 1–16 concurrent password checks |
| access.basic_auth.users | table, required | 1–128 usernames, each 1–128 ASCII nonspace/no colon, Argon2id PHC values |
| access.hotlink.prefixes | string array, required | 1–32 unique canonical slash-terminated prefixes |
| access.hotlink.allowed_hosts | string array, required | 1–128 exact case-insensitive DNS/IPv4 names, no wildcard |
| access.hotlink.allow_missing | bool, false | Allow absent Referer |
| access.bandwidth.bytes_per_second | integer, required | 1024–1073741824 per response body |
| response.headers | string map, {} | Up to 32 supported headers, values <=4096 bytes |
| response.routes | array of tables, [] | Up to 32 unique canonical slash-terminated prefixes and header maps |
| response.errors | string-to-path map, {} | Up to 16 entries; allowed codes 403/404/405/406/413/429/500/502/503/504 |

Verified at [1df1382](https://github.com/StefanoV1989/Phrunner/commit/1df1382d81e01fcbc0d1c850e55e2c8a7f137b56), [full regression and benchmark](https://github.com/StefanoV1989/Phrunner/actions/runs/48528011462), [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48528011437) and [raw performance artifact](https://github.com/StefanoV1989/Phrunner/actions/runs/48528011462/artifacts/16395604626). Automated feature gate passed; not a stable production release.

See [HTTP access guide](access.md) for exact behavior, precedence, supported headers, security, examples and rollback.


## Logging and metrics batch A — structured access events (candidate)

Optional top-level `[logging]` table: required `directory` pre-existing private worker-owned directory (no group/world mode bits, outside application root, config-relative path); `queue_capacity` 64..65536 default 4096; `max_file_mib` 1..1024 default 32; `keep_files` 1..32 default 4; `slow_ms` 0..3600000 default 0 disabled. Dedicated writer thread, bounded nonblocking enqueue; per-generation exclusive 0600 JSONL files `access-PID-random-index.jsonl`, pinned directory fd, rotate before cap, delete oldest of this generation only. Operator must retain/clean historical generations separately; not tamper-proof against worker UID, no cross-generation quota. Disk/rotation failure disables further writes and increments counters, HTTP continues. Graceful shutdown joins writer after request runtime teardown; filesystem stalls may delay drain. Generated request ID (random 128-bit generation + counter), replaces inbound X-Request-ID and sets response header and PHP SAKER_REQUEST_ID when enabled. Events include timestamp, standard method or OTHER, socket peer, effective IP if validated, actual transport, response status, bytes yielded by body (not wire delivery), duration through body completion/drop, complete/cancelled/body_error and slow flag. No URL/path/query, headers, credentials, cookies, request or response bodies logged. Effective IP can be null on early rejection; peer still present. Reserved ACME handler and master/pre-HTTP transport events not included yet. Atomic request/status/byte/active/drop/write-failure counters internal; protected metrics exposure, runtime/management events, rotation retention across generations and more tests follow. Disabled path no ID, clock, queue or I/O. Config restart/revision. Candidate ordinary push only, no native CI until grouped checkpoint.


## Logging batch B — protected Prometheus metrics (candidate)

Optional `[logging] metrics=true` (bool default false) starts a generation-specific private Unix socket `m-PID-random.sock` inside the logging directory, mode 0600. No public HTTP route, no TCP listener, same worker UID/root access only. `curl --unix-socket /absolute/path/m-...sock http://localhost/metrics`; select the exact live generation; socket path must fit OS Unix path limit, socket removed on graceful runtime drop (crash can leave stale files). Bounded 16 concurrent scrapes, 4096-byte request cap, 2s deadline, only GET /metrics HTTP/1.0/1.1, no app invocation. Fixed-cardinality metrics for started/finished/cancelled/active requests, response status class, body bytes/errors, dropped records, write errors, slow count, native admission usage and cumulative request-duration histogram (seconds). Counters reset on worker generation, scrape is a non-transactional atomic snapshot. No IP/URL/request IDs as labels; no external services required. Metrics currently require configured logging; independent metric-only mode, master/management/runtime error events, retention across generations, rotation/saturation tests and final manual remain. First grouped checkpoint verifies batches A/B; no benchmark yet.


## Logging batch C — metric-only mode, generation retention and runtime events (candidate)

A/B full [checkpoint](https://github.com/StefanoV1989/Phrunner/actions/runs/48542912013) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48542912135) green. `[logging] access_log` bool default true; false requires metrics=true and creates no JSONL or writer thread, still records counters/request IDs. `history_files` integer 0..1024 default 16 limits closed generated JSONL files across worker generations when logging starts or rotates, separate from per-generation keep_files. Live current files protected by flock; retention lock nonblocking, concurrent maintenance can defer cleanup to next start/rotation. Scan at most 4096 directory entries; only exact generated name, regular worker-owned 0600-style single-link files, no symlinks; retain newest by mtime, ignore locked files. Dedicated directory per site required, not tamper-proof against same worker UID; historical files beyond cap may remain until next maintenance; no deletion of unrelated files or stale sockets. Runtime fixed event codes worker_started, worker_stopped, php_execution_failed and persistent_generation_unavailable, no raw error strings/credentials; failures correlated by request ID and runtime_failures_total counter. Worker thread shutdown precedes writer drain. PHP user-generated warning/error message text and startup diagnostics remain existing separate stderr/PHP logging, not claimed redacted. Test metric-only and lifecycle added. Ordinary push; native validation pending. Master management and further stress tests next, no benchmark until area closure.


## Logging batch D — optional master/management audit (candidate)

Master top-level `audit_log = true` (default false) emits bounded structured `SAKER_AUDIT` JSON lines to stderr, intended for systemd/journald or an external supervisor's protected rotated sink. Supervisor queue 1024, dedicated writer thread, dropped-record summary at exit; lifecycle, worker start/exit/restart, catalog and deployment accepted/rejected with configured site/PID/generation only. Management commands with MASTER_TOML first argument record fixed command and success/failure (not CLI arguments, secrets, paths or raw error messages); invalid/unreadable configs cannot opt in. Existing diagnostics remain unchanged, not guaranteed redacted. Offline commands without master config not included. No per-request disk I/O or audit work on dispatcher path. External retention required for stderr; blocked stderr can delay audit drain on shutdown. Worker retention now takes directory flock around creation and scan, preserves active locks, tests old files, symlinks and unrelated files. C/D candidate, next checkpoint will cover integration; no benchmark yet. Remaining ACME request log, effective IP on denied ACL/rate and rotation/saturation/management tests before closure.


## Logging batch E — correlated PHP diagnostics and expanded tests (candidate)

Telemetry now captures effective IP even on ACL/rate rejection after successful trusted identity validation; malformed trusted headers still leave effective IP null. Reserved worker ACME requests receive request IDs and access records without logging tokens and use actual socket IP only; master-handled ACME/redirect and pre-HTTP failures remain outside worker request scope. `[logging] redact_php_diagnostics` bool default true when logging is configured: request-scoped native SAPI log_message callback counts diagnostic messages without copying raw text, emits fixed php_diagnostic event with count and request ID, increments saker_php_diagnostics_total; false retains existing raw stderr diagnostic output in addition to structured count. No telemetry config retains existing PHP behavior. Native request execution failure (including non-streaming script failure) correlated separately. Explicit PHP file logging, application stdout/body, direct native stderr, pre-request startup/persistent bootstrap and master existing diagnostics remain outside this redaction boundary; do not claim all output sanitized. ABI fields updated together in Rust/C. Tests cover queue saturation deterministically, rotation with tiny test cap, closed history versus live locks, PHP request ID/diagnostics, denied effective identity and master lifecycle audit. Full C–E checkpoint requested; final benchmark deferred until checkpoint green and any remaining operational coverage review. Manual consolidation mandatory after closing benchmark.


## Logging batch F — final coverage and closing gate (candidate)

C–E passed [full regression](https://github.com/StefanoV1989/Phrunner/actions/runs/48576456175) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48576456297); no benchmark requested then. Final batch emits structured master HTTP policy audit events for completed ACME challenge, HTTPS redirect and parsed invalid policy responses when audit_log=true: known site, status, actual socket peer IP, elapsed microseconds, write success, fixed event name; never raw path/query/challenge token or headers. Application handoff is not duplicated; unknown/unclassified hosts, TCP/TLS failures before classification, timed-out policy requests and standalone challenge responder remain outside these events. No public metrics exposure. Audit tasks are drained/dropped before the audit writer closes. Bodyless HEAD/1xx/204/304 responses are correctly completed in telemetry without counting discarded bytes; tests cover cancellation before response, response drop, complete bodies and HEAD. Dual ingress tests now require successful/rejected management audit, site deployment audit and policy HTTP statuses. Rotation/retention, bounded queue, native redaction, effective IP and metrics-only were already tested in the previous green checkpoint. This final candidate requests the full functional/security gate plus original immutable PHP benchmark (4f446dc7006d7b8d6c10e1817e3bbeecc186c3db). Do not close until both are green and manual consolidated. Remaining release audit: feature-on throughput, longer soak, privacy/retention policy and external journald/operator deployment; logs are operational diagnostics, not tamper-proof or guaranteed lossless.
