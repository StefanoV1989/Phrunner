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


## Logging and metrics — verified

| Key | Default | Valid values / meaning |
|---|---|---|
| logging.directory | required | Existing private worker-owned directory outside app root; config-relative or absolute |
| logging.access_log | true | bool; false requires metrics=true |
| logging.metrics | false | bool, private Unix socket |
| logging.queue_capacity | 4096 | 64–65536 events |
| logging.max_file_mib | 32 | 1–1024 MiB per JSONL file |
| logging.keep_files | 4 | 1–32 per generation |
| logging.history_files | 16 | 0–1024 closed files across generations |
| logging.slow_ms | 0 | 0–3600000 ms; zero disables slow flag |
| logging.redact_php_diagnostics | true | bool; suppress raw request SAPI diagnostic stderr when enabled |
| master audit_log | false | bool, optional structured stderr events |

Verified source [b1bba37](https://github.com/StefanoV1989/Phrunner/commit/b1bba37d9350904089614b6f02e933f1285f6145), [regression + original baseline](https://github.com/StefanoV1989/Phrunner/actions/runs/48669949931), [CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48669949796), [artifact](https://github.com/StefanoV1989/Phrunner/actions/runs/48669949931/artifacts/16467910682).

See [logging manual](logging.md) for events, metrics names, examples, retention, privacy, failure handling and rollback.


## Reverse proxy batch A/B — pinned HTTP/HTTPS upstream (candidate)

Optional `[proxy]` with `[[proxy.routes]]`, longest canonical slash-terminated normalized prefix after SakerFile and hotlink checks, before static/PHP/cache. Up to 32 routes. Required `address` literal loopback SocketAddr, port >=1024 and not worker listen port, `host` DNS/IPv4 name; no client-selected target, DNS resolution, redirect following, CONNECT, TRACE, Upgrade or automatic retry. Local upstream trust and firewall/tenant network isolation remain administrator responsibility; broader remote upstream allowlist to be designed separately. `tls` bool false; true requires `ca_file` protected explicit PEM trust store outside app (max 256 KiB/64 certificates); verified hostname/SNI, no insecure option. HTTP/1.1 upstream, one connection per request initially. Original encoded path/query preserved; rewrites only canonical URI-safe bytes, no prefix stripping. Inbound forwarding, Cloudflare, request ID and hop-by-hop/nominated headers stripped, outbound Host fixed, X-Forwarded-For/Proto rebuilt from validated identity/scheme, request ID from telemetry when enabled. Authorization default false per route, additionally existing PHP/SakerFile forwarding veto; Basic Auth consumes it upstream of proxy. Cookies/ordinary application headers preserved. Internal delivery headers stripped on both sides pending dedicated feature. Upstream response body streaming, no PHP response cache, no recompression, response status/body preserved, custom errors only server-generated. Bounded buffered upload initially (not yet streaming), max_request_mib 1..16 default 8; max_response_mib 1..1024 default 256; max_inflight 1..128 default 32; connect_timeout_ms 100..10000 default 3000; timeout_ms 1000..300000 default 30000 absolute from body receive through response, >= connect timeout. 413 upload limit, 408 upload deadline, 503 admission, 502 upstream failure/known body limit, 504 upstream deadline; after headers body limit/deadline aborts body rather than rewriting status. Permit and connection follow response body/drop. PHP entrypoints=[] enables PHP-free upstream/static site without Zend/DB pools initialized. Tests real local HTTP and TLS CA/hostname rejection, encoded path, headers, POST, upload cap and invalid remote address. Candidate checkpoint only; no benchmark yet. Remaining: streaming upload, upstream connection pooling, SSE with bounded idle/total lifetime, WebSocket, further request-smuggling/timeout/cancellation tests, remote pinned upstream policy, managed validation and final benchmark/manual sign-off. Load balancing and protected internal delivery remain separate milestones.


## Reverse proxy batch C — streaming upload and bounded upstream keepalive (candidate)

A/B passed [regression](https://github.com/StefanoV1989/Phrunner/actions/runs/48687952017) and [CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48687952123), with SAKER_REVERSE_PROXY_OK and header_boundary confirmed. New per-route `stream_upload=true` (default false) streams body frames under same request cap/deadline, no full-body allocation, known oversize rejected before connection; chunked/unknown-length overflow or timeout can occur after partial delivery, never retry or promise rollback. Buffered default retained. Upstream early response may precede complete upload; incomplete connection discarded. `pool_idle_per_route` 0..8 default 0, `pool_idle_timeout_ms` 1000..60000 default 15000; pool private to route/site/generation, <=32*8 idle plus <=128 admitted requests, no cross-route sharing, no lock across await, expiry reaped about every second, sender readiness checked before reuse. Only fully consumed HTTP/1.1 responses without close and completed upload return connection; cancellation, body limit, protocol errors and deadlines close it. Stale sender can be replaced only before sending; never retry after send_request (including safe methods). Pool disabled sends Connection: close. Both optional features independent. Ordinary push; next grouped checkpoint includes tests and SSE. No benchmark until macroarea closure.


## Reverse proxy batch D — live SSE and streaming/keepalive integration (candidate)

Per-route optional `sse_max_duration_ms` 1000..3600000, with `sse_idle_timeout_ms` 100..120000 default 15000 and <= total. Only GET 200 with upstream Content-Type text/event-stream (case-insensitive, optional parameters) receives extended lifetime after headers; initial connect/upload/header deadline unchanged. Stream frames immediately; reset idle deadline on nonempty data, keep max_response_mib cap, no-store, no server cache or SSE connection reuse. Other responses retain ordinary absolute deadline. Timeout/limit after headers aborts body, not a fabricated second status. No automatic reconnection; application/client owns Last-Event-ID/retry behavior. Demand-driven timers include slow downstream backpressure; no unbounded buffering. Tests exercise separate actual upstream TCP connection IDs, reuse and idle expiry, cross-route isolation, partial chunked/fixed upload before client finishes, finite SSE and idle abort/recovery. Combined C/D checkpoint requested, no benchmark. Still to implement WebSocket, pinned authorized remote upstreams, more abuse and managed deployment tests, final benchmark and documentation sign-off.


## Reverse proxy batch E — pinned remote TLS and WebSocket tunnel (candidate)

C/D plus master audit correction passed [full regression](https://github.com/StefanoV1989/Phrunner/actions/runs/48695444170) and [CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48695444168). Optional `proxy.allowed_remote` exact literal SocketAddr array (<=32 unique entries); remote requires verified TLS and explicit address membership, port 443 or >=1024, no DNS, no redirects, no client destination. Reject unspecified/loopback as remote, IPv4 link-local/multicast/reserved high ranges, IPv6 outside global/ULA or with scope/flow, and listener port. Loopback existing rule unchanged. Remote cleartext deliberately not supported initially; operator must additionally restrict egress and trust chosen service. Isolated master verifies upstream CA and ancestors are root-owned protected paths. Per-route `websocket_max_duration_ms` 1000..86400000 opt-in, `websocket_idle_timeout_ms` 100..300000 default 30000 <= total, `websocket_origins` exact serialized HTTP(S) origins <=32 (browser Origin present must match; missing Origin allowed for nonbrowser, not authentication). HTTP/1.1 GET upgrade only, version 13, single valid 16-byte base64 key, no request body, verify upstream status/Upgrade/Connection/accept hash/selected subprotocol, reject unsolicited extensions and malformed/nominated handshake metadata; no extension negotiation. Fresh pinned HTTP/TLS connection, never reuse or retry upgraded connection, opaque bidirectional tunnel bounded 8KiB per direction, shared inactivity and absolute lifetime, hold proxy and configured request admission until task exit; worker shutdown drops tunnel, client reconnect responsibility. HTTP response bandwidth policy incompatible with WebSocket routes (reject config rather than silently bypass pacing). HTTP/2 extended CONNECT and frame-level enforcement/compression not implemented. Non-101 upstream handshake maps to 502, no automatic fallback. Ordinary batch push; focused integration tests next. No benchmark yet.


## Reverse proxy batch F — real WebSocket, remote TLS and managed deployment coverage (candidate)

Added real upgrade/echo/ping/close tests for HTTP and TLS upstreams using worker HTTP/1.1 upgrade path with H2 SETTINGS cap enabled, bad Origin/key/accept/subprotocol/extensions, extension stripping, request-admission lease through tunnel and idle release. Tests remote TLS via runner nonloopback local interface with explicit allowlist, wrong/unlisted/metadata/cleartext destinations rejected, positive --check-config control, unit address and handshake boundaries. Existing isolated dual-ingress suites now route both sites to local approved HTTP upstream, validate real effective IP/scheme and fixed per-site Host, and recheck after generation swaps. No native benchmark yet. This is a grouped functional checkpoint before closing benchmark; production behavior still candidate until CI confirms all tests. Follow-up: inspect remaining managed TLS/WS variants, resource/lifetime and HTTP failure behavior, then benchmark and mandatory post-benchmark manual consolidation. Load balancing and protected internal delivery remain separate areas.


## Reverse proxy closing candidate — WebSocket TLS fixture and final gate

[Checkpoint 48699283694](https://github.com/StefanoV1989/Phrunner/actions/runs/48699283694) compiled and passed three proxy unit tests, SAKER_REVERSE_PROXY_OK (including real nonloopback pinned TLS and rejection cases), SAKER_REVERSE_PROXY_STREAM_OK; [CLI 48699283695](https://github.com/StefanoV1989/Phrunner/actions/runs/48699283695) passed. WebSocket integration stopped on 502 instead of 101, content-length 20 consistent with 'Upstream unavailable'; the previous assertion omitted path/body, so exact TLS error not captured. Source review found self-signed req -x509 fixture could be CA:TRUE used as server end entity, correctly rejected by Rustls. Replace with explicit CA and distinct CA:FALSE SAN leaf, verify sslserver purpose/hostname using openssl before test, trust only CA. Add wrong-host WSS negative control, explicit path/response-body diagnostics, positive config validation, absolute WebSocket lifetime under continuous ping and existing idle/admission/echo checks. Keep TLS verification and all runtime security checks unchanged. Improve strict audit framing failure diagnostics without ignoring malformed records. No new routine intermediate checkpoint: request closing full regression and original immutable paired benchmark against 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db. Master/satellite proxy integration has not yet executed on this candidate; final gate must pass all tests before manual sign-off. Remaining scope limitations: HTTP/1.1 WebSocket upgrade only, no extended CONNECT, no frame inspection or negotiated extensions; remote TLS only with explicit literal endpoint/CA; feature-on throughput and soak remain release acceptance. Load balancing is separate and cannot start until verified documentation closure.
