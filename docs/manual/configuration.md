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

### Static HTTP options (candidate)

Optional top-level worker `[static]` table. `cache_max_age` integer 0..31536000 seconds, default 0 (Cache-Control: no-cache). HTML always revalidates, approved other static assets may use configured max-age, with Expires. No effect on PHP, SakerFile cache or TLS. Use restart/approved worker revision to change. No custom MIME overrides in this batch. See [static guide](static-http.md).

### Static large file and encoding options (candidate; supersedes 16 MiB cap)

| Key | Type / default | Limits and behavior |
|---|---|---|
| static.max_file_mib | integer, 1024 | 1..16384 MiB; source and selected sidecar cap, over-limit source 404 |
| static.stream_timeout_seconds | integer, 900 | 30..3600, checked on stream demand/read; not a socket idle deadline |
| static.gzip | bool, false | Static gzip negotiation/encoding only |
| static.brotli | bool, false | Static Brotli negotiation/encoding only |
| static.precompressed | bool, true | Prefer fresh sibling .gz/.br for each enabled coding; no effect when both off |

No PHP or upstream compression. On-demand compression is bounded to 256 B..1 MiB and four concurrent encoders per process. See static guide for negotiation, limits, cache and file-safety rules. Restart or approved revision required. CI pending.


## Static HTTP A/B verified — 2026-12-10

[x] Candidate `11c0b261932eef2f2b9a260bc3df0f4c11419ec4`: full functional checkpoint [48507060469](https://github.com/StefanoV1989/Phrunner/actions/runs/48507060469) and public CLI [48507060475](https://github.com/StefanoV1989/Phrunner/actions/runs/48507060475) green, including static validators, ranges, streaming and Gzip/Brotli decoding/sidecars. Paired benchmark intentionally skipped; static macroarea remains open.

## Static HTTP batch C — configured resolution (candidate)

Optional worker `[static]` settings: `index_files` array 0..16 unique safe HTML basenames (.html/.htm), default `["index.html"]`, tried in order; empty disables static indexes, PHP fallback remains. `directory_redirect` bool false by default; GET/HEAD to actual confined directory without slash gets 308 preserving encoded query, except rewritten requests. `mime_types` table up to 64 new lowercase alphanumeric extensions (1..24 characters, no dot) to lowercase type/subtype (letters/digits/underscore/dot/plus/hyphen, no parameters, max 127 characters); no built-in overrides, protected/source/sidecar extensions rejected. Map trusted public assets only: this explicitly exposes otherwise unserved types, not a content detector; nosniff retained. `spa_prefixes` array up to 32 unique canonical slash-terminated ASCII URL prefixes, empty default; `spa_index` canonical public HTML path default `/index.html`. SPA only on PHP-free sites, GET/HEAD, non-rewritten, extensionless missing paths in explicit prefix with positive text/html Accept; no wildcard, existing object, unsafe path, denied route, dotted asset or non-HTML API fallback. Use narrow `/app/` instead of `/` if API namespaces exist. HTML revalidates and adds Vary: Accept. Index, redirect destination and SPA target independently checked against pinned SakerFile; any non-Pass refused, no recursive rewrite. openat2 confinement retained. Worker restart or approved revision required. No new CLI. Tests added in tests/static_routes.py; no native validation yet. Directory listing (scoped, bounded, disabled by default) and final macroarea benchmark remain. No benchmark requested for this intermediate push.

```toml
[static]
index_files = ["home.htm", "index.html"]
directory_redirect = true
spa_prefixes = ["/app/"]
spa_index = "/shell.html"
[static.mime_types]
xyz = "application/x-example"
```


## Static HTTP batch D — scoped directory listing and closing gate (candidate)

`[static] directory_listing_prefixes` is an array of up to 32 unique canonical ASCII slash-terminated directory URL prefixes (default empty, listing disabled). It applies only to PHP-free sites and real public directory URLs within those prefixes, after configured HTML index lookup; no override of PHP routing. Optional `directory_redirect` separately controls slash redirects. GET/HEAD only (405 otherwise); generated HTML identity only (406 if identity excluded), no-store, nosniff, restrictive CSP and no-referrer. Listing uses pinned no-symlink directory fd, Linux `/proc/self/fd` must be available, up to 1024 scanned entries and 256 KiB generated HTML; over-limit/error fails closed with 404. Only known static files and safe subdirectory names, independent SakerFile checks; omit hidden/protected, unknown extensions, symlinks, special objects and non-UTF8 names. Escape HTML labels and percent-encode relative links. No parent link, no file size or absolute filesystem path. This is not authorization; choose narrow administrator-controlled public prefixes. Restart or approved worker revision required. Test covers scope, ordered index priority, unsafe names/links, denied and oversize listings, HEAD/POST and encoding exclusion. Batch C/D now submitted together with full functional/security/compatibility and original fixed-baseline performance gate using `[benchmark]`. Do not mark static macroarea closed before both workflows and paired screen pass. No claim of performance or production readiness yet.

```toml
[static]
directory_redirect = true
directory_listing_prefixes = ["/downloads/"]
```


## Static HTTP and compression — automated macroarea CLOSED (2026-12-10)

[x] Batches A–D verified at `72ac727f1009447b08ce58e02f03d8a21c56ffcd`: public CLI [48510100197](https://github.com/StefanoV1989/Phrunner/actions/runs/48510100197), full functional/security/compatibility and benchmark [48510100156](https://github.com/StefanoV1989/Phrunner/actions/runs/48510100156), both green. Logs confirm SAKER_STATIC_HTTP_OK, SAKER_STATIC_STREAM_COMPRESSION_OK and SAKER_STATIC_ROUTES_OK. Original fixed baseline `4f446dc7006d7b8d6c10e1817e3bbeecc186c3db`: /ping C25 RPS -0.092%, p95 -0.767%, p99 -4.263%; /ping C100 RPS +0.370%, p95 -2.262%, p99 -2.717%; /route/172/999999 C25 RPS -0.294%, p95 -0.323%, p99 -0.896%. All gates passed. [Raw results](https://github.com/StefanoV1989/Phrunner/actions/runs/48510100156/artifacts/16386062655). This is the uncached direct PHP regression screen, not a static/compression throughput benchmark; dedicated enabled-feature workloads, large dynamic/PHP compression policy review and final release benchmarks remain separate release work. Scope restrictions and documented operational limitations remain. Next macroarea: access policies, rate/connection limits, trusted identity dependencies, basic auth, custom response headers and error pages, in batches under existing CI cadence. No production readiness claim; no code change in this closure.


## HTTP access batch A — IP policy, trusted identity and request rate (candidate)

Worker `[access]` optional: `allow`, `deny`, `trusted_proxies` arrays of up to 256 IPv4/IPv6 addresses or canonical network CIDRs each, default empty; deny wins, nonempty allow requires match, empty allow otherwise permits. IPv4-mapped peers normalized; use IPv4 range notation; zero-prefix allowed for ACLs but not trusted proxies. `forwarded` enum `off` (default), `x_forwarded_for`, `cloudflare`; non-off and nonempty trusted_proxies require each other. Only actual trusted socket peers may supply one consolidated header; XFF bounded to 2048 bytes/32 plain IPs, walk right to left stopping at first untrusted hop; all-trusted/missing/malformed/duplicated/Connection-nominated rejected 400. Cloudflare mode trusts only configured direct peers and one plain CF-Connecting-IP; operators must keep CIDRs current and restrict origin ingress, no automatic provider trust. Untrusted claims ignored. Real transport remains scheme authority (forwarded scheme not implemented yet). Active policy sets PHP REMOTE_ADDR to effective client, REMOTE_PORT=0 for forwarded identity, suppresses raw identity/forwarding headers from CGI; when no policy is configured the existing legacy CGI header behavior remains, never used by Saker for access decisions. Existing ACME HTTP-01 reserved responder intentionally exempt from site access policy. Access runs before SakerFile, static, cache, PHP, 403/400 no-store. Optional `[access.rate]` per site per effective IP token bucket `requests_per_second` and `burst` required integers 1..100000; `max_clients` default 16384, 64..262144 divisible by 64. 64 randomized shards, fixed per-shard capacity, idle cleanup at capacity once/sec after max(60s, burst/rate); full or contended shard returns 503 rather than evict active client/bypass; exhausted bucket 429 Retry-After:1, no-store. No queue or external service. Limits are process-generation-local, reset on restart, not distributed or aggregate across overlapping revisions. No lock/clock/map on disabled path. Site-wide only; later path-specific rules, actual TCP limits, concurrent HTTP streams, trusted scheme, Basic Auth, headers, errors, hotlink and bandwidth remain pending. Config restart/approved worker revision. Added unit and integration tests; ordinary push, native checkpoint not yet run.


## HTTP access batch B — TCP admission (candidate)

Optional `[access.connections]` with required integer `max_total` 1..65536, `max_per_ip` integer 0..max_total default 0 (off). Bounds actual accepted TCP sockets per site process/generation, not HTTP requests; shared across dual HTTP/HTTPS ports, actual socket peer IP (not forwarded identity), IPv4-mapped normalized. A lease follows socket through TLS handshake, keepalive and HTTP/2; release on failure/close. Global semaphore and optional 64 sharded active-IP maps bounded by active socket count, no queue; overload/contended shard closes new socket before HTTP/TLS handshake (not HTTP 429). TCP limit does not replace existing max_inflight PHP/static admission; HTTP/2 stream-specific policy and bandwidth remain separate. Managed handoff limit applies after master classification/descriptor transfer, before worker TLS; master classifier retains its existing bound, not a host-wide connection quota. Direct HTTP uses limited listener only when configured; direct TLS configured path uses bounded native handshake listener (128 pending, 5s) with same Rustls cert/expiry and ALPN H1/H2, while disabled path keeps existing axum-server. Across old/new generations limits are independent; no shared global quota or proxy-identity per TCP connection. Config restart/revision. Tests include direct HTTP/TLS keepalive and handshake lease, unit mapped IPv4 and global exhaustion; managed handoff tests existing, explicit enabled-policy managed coverage still required. Batch A/B checkpoint requested, no benchmark until macroarea closure. Trusted scheme, stream limits, Basic Auth and response policies remain.

```toml
[access.connections]
max_total = 1024
max_per_ip = 32
```
