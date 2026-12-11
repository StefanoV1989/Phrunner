# Protected internal file delivery (candidate)



## Protected internal file delivery — batch A (candidate)

Load Balancing verified and separately documented. Initial native implementation `private_delivery` table, 1..16 named mappings to disjoint existing directories relative to application root, outside public tree; no public URL location or symlinks. `allow_php` false default, `max_file_mib` 1..16384 default1024, `stream_timeout_seconds` 30..3600 default900, `max_inflight` 1..128 default16 separate admission. PHP completed HTTP 200 may return `X-Server-Internal: mapping/relative-file` to authorize GET/HEAD; duplicate/malformed targets fail closed; path ASCII segment restrictions, normalized protected-path rules, no PHP-like files, pinned directory/openat2 confined regular file and nlink==1; use already-open descriptor for bounded static range/HEAD streaming, attachment octet-stream/nosniff/private no-store, no compression; discard originating body/headers, transfer request lease and apply site response policy/pacing. Strip internal control headers from client CGI and PHP responses, never cache control responses; PHP cache bypass site-wide when allow_php enabled to ensure authorization executes for every request. PHP flush cannot authorize delivery, rejected. Legacy X-Accel-Redirect header stripped, not interpreted. Existing deployment trust assumptions for private roots/hard links/mounts remain; not a sandbox against malicious OS-level tenant code. Candidate, not verified; proxy opt-in integration, end-to-end tests, security review and final full gate remain. No intermediate native regression.

```toml
[private_delivery]
allow_php = true
max_file_mib = 1024
max_inflight = 16
[private_delivery.mappings]
files = "private/downloads"
```

PHP after its own access check: `header('X-Server-Internal: files/report.pdf');` then return HTTP 200 without flushing. Not a public URL or user-supplied absolute path. Do not echo request parameters into the directive without application authorization.


## Protected delivery — batch B: neutral PHP contract (candidate)

Owner-approved full scope: native `X-Server-Internal`, opaque expiring links, session/credential binding, revocation, limited-use and completed-transfer tracking with safe Range/resume, optional IP binding, dynamic bounded memory/private spool, streaming, shared atomic state across satellites, audit/redaction and cleanup. Public PHP API names planned as `server_create_download`, `server_create_download_from_data`, `server_revoke_download` (not implemented in this checkpoint). No brand prefix in new PHP/control interfaces. Keep existing standard CGI `SERVER_SOFTWARE=PHrunner/0.1` for compatibility; local trusted `SERVER_PRIVATE_DELIVERY=1` if PHP private delivery enabled, otherwise 0. Client-supplied HTTP headers cannot populate that CGI variable; never trust HTTP_* or the software string for authorization. Old candidate X-Saker-Internal fails closed; X-Accel-Redirect and X-Sendfile are stripped, not interpreted. New control is stripped in both directions of ordinary proxy routes, PHP CGI and buffered/streaming response handling, and vetoes cache. Native functions are capability-checked via function_exists when implemented. One lightweight functional CI at grouped midpoint, no benchmark there; full functional/security regression and fixed original paired benchmark only at macroarea close, followed by separate verified manual sign-off. Batch B source candidate, not yet tested. Next registry + authorized issue/redeem and delivery tests, then midpoint CI. Do not mark complete yet.

### Portable PHP download selection (candidate)

Perform application authorization first and derive mapping/path from trusted data. Configure Nginx internal alias or Apache mod_xsendfile and its allowed paths separately; server identification alone does not prove the module or location is enabled. Use a deployment setting for external offload and fall back to PHP streaming when absent. 

```php
if (($_SERVER['SERVER_PRIVATE_DELIVERY'] ?? '0') === '1') {
    header('X-Server-Internal: files/report.pdf');
    exit;
}
// For nginx: only when an internal alias is configured, emit X-Accel-Redirect.
// For Apache: only when mod_xsendfile is enabled and allowed, emit X-Sendfile.
// Otherwise use an authorized bounded PHP stream. Never use a client path.
```

`SERVER_SOFTWARE` is the SAPI-provided software string (not a security boundary; reverse proxies and FastCGI settings may change it). The new capability variable is local to this runtime. No client-facing header is required. 


## Protected delivery — batch C: bounded ghost-token state (candidate)

New isolated Rust `download_registry` module: 256-bit OS CSPRNG opaque base64url tokens, only domain-separated SHA-256 token/credential digests kept; bounded entries (1..16384), TTL up to 24h, max uses 1..100, optional explicit authenticated credential/IP binding, one atomic active lease per token, revocation, expiry cleanup, limited-use accounting and bounded merged half-open byte intervals for resumable single-use transfers. Drop releases interrupted lease; completion counts only actual body emission supplied by future trusted adapter, not client disk receipt. HEAD inspection does not consume a use. Partial tracking is opt-in single-use; range fragmentation above 128 invalidates rather than grows without bound. Unit fixtures cover scope/expiry/revocation, concurrent claims, limited-use, overlapping ranges, optional IP and empty files. Process-local component ONLY: no public route, PHP API or cross-satellite claim yet. Next integrate confined descriptor issuance, explicit credential source, reserved route after site access checks, body emission/revocation and log redaction, then native PHP registration and grouped midpoint CI without benchmark. Shared state/generation handling, dynamic data and final gate remain mandatory. No CI result claimed.


## Protected delivery — batch D: PHP issuance and HTTPS redemption (candidate)

Optional `private_delivery.ghost_links=true` requires allow_php. Process-local registry cap 256, pinned confined descriptors with inode/mtime/ctime/size checks, TLS-only issuance/redeem, relative /_server/download/<43-char token> reserved from static/PHP/proxy, site access/basic auth/hotlink before route; namespace bypasses app rewrites (rewrites into it rejected). Native `server_create_download(path, options=[]): string|false`, `server_revoke_download(url): bool` registered in both existing PHP modes. Defaults ttl=300, max_downloads=1, resume=true, bind_session=true, bind_ip=false. bind_session means per-link random 256-bit proof in Secure HttpOnly SameSite=Lax host-only cookie scoped to exact URL; PHP must authorize creation, no automatic interpretation of JWT or PHP session; browser navigation sends proof without Authorization header. Explicit bind_session=false produces shareable bearer URL. Optional binding to effective trusted IP. Issuance marks no-store; no client-supplied server capability; SERVER_GHOST_DOWNLOADS=1 only when feature enabled and effective HTTPS. Redeem builds bounded static response, strips validators, keeps no-store/nosniff, attaches safe ASCII filename, no-referrer, tracks actual emitted frames (not saved bytes); HEAD does not consume. Revocation/expiry checks during polling; in-flight buffers cannot be recalled. Direct file handoff now also returns safe ASCII filename. Native API/HTTP path still candidate, not compiled; add real HTTPS fixture, cleanup task, midpoint CI and remaining cross-satellite/dynamic storage after validation. Browser cross-origin API calls must include credentials and correct CORS; JWT bearer headers are not sent on navigation. Cross-site cookie restrictions may require same-site API domain or authenticated fetch fallback. No production or distributed guarantee yet.


### Midpoint acceptance (requested, results pending)

Dedicated `[private-midpoint]` workflow job compiles only native worker, runs private delivery/registry/ghost Rust unit tests and real PHP HTTP/HTTPS integration, no paired benchmark, no complete master or multi-PHP suite. Same tests are added to final full gate. TLS fixture covers authenticated JSON issuance, automatic scoped proof cookie, copied URL and wrong proof denied, HEAD non-consuming, two complementary byte ranges, limited-use, expiry, revoke, changed file, confined path and explicit bearer mode. No real browser/cross-site/CORS validation yet. Workflow is requested on this commit; record actual result before proceeding. Process-local state remains the current limitation, including generation/restart loss; distributed state, dynamic storage and complete operational controls remain.

### React API and native browser downloads

After authenticating the API call, PHP may issue a bound HTTPS ghost link and return JSON; it must check for false. For same-origin React, use fetch/axios to get JSON, then navigate to the returned relative URL. The native proof cookie is set on issuance; never return the proof in JSON or add it to the URL. Use the issuing API origin for navigation. For a separate same-site API origin, use credentials: 'include' (fetch) / withCredentials: true (Axios), exact permitted CORS origin and Access-Control-Allow-Credentials: true. Browser navigation does not forward custom bearer Authorization; the proof cookie is independent of the JWT. It is a proof of possession of the issuing browser, not a live application-session check; logout must revoke outstanding links if required. Truly cross-site cookie restrictions may prevent the flow; prefer same-site deployment or authenticated fetch/Blob. 

```php
$url = server_create_download('files/report.pdf', ['ttl'=>300, 'max_downloads'=>1, 'bind_session'=>true, 'resume'=>true]);
if ($url === false) { http_response_code(503); return; }
header('Content-Type: application/json');
echo json_encode(['url'=>$url]);
```

For direct X-Server-Internal, React receives HTTP file bytes, not JSON; a normal browser navigation downloads automatically (cookie auth), whereas Axios/fetch must handle Blob or stream explicitly. Both modes emit an ASCII attachment filename; custom filenames and dynamically generated data are future work.


## Protected delivery — batch E: generated files (candidate)

Midpoint verified green on [c9f4e5c](https://github.com/StefanoV1989/Phrunner/commit/c9f4e5c1bde9b90962c73f4f3ea180097d1e0a03), [focused CI](https://github.com/StefanoV1989/Phrunner/actions/runs/48741804826) and [CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48741804841). Full regression/benchmark intentionally skipped. Added native `server_create_download_from_data(data, filename, options=[]): string|false` with the same cookie, token and policy contract. Binary-safe input; ASCII safe attachment name; zero-length supported. <=1 MiB uses anonymous sealed memfd, larger uses explicit `dynamic_spool_mapping` selecting an existing private mapping and Linux O_TMPFILE (no named fallback); <=64 MiB per call and existing max_file_mib cap. Per-process quota 64 MiB memory / 512 MiB disk in KiB units, held with the registry entry/lease, descriptor cleanup on last reference or crash. Larger generated files can be built incrementally into private application storage and issued with the existing file API; native incremental upload API not implemented. Existing pinned-file rules unchanged. Real fixture extended for binary/empty/memory/spool delivery, invalid filename and no named temporary files. Source candidate; no second CI requested yet. Next shared generation/satellite state and tests, operational audit, final full gate with baseline then documentation.


## Protected delivery — batch F: generation-independent broker core (candidate)

Master currently routes TLS by SNI and publishes one host slot per site; token-level routing to retired workers would require decrypting traffic in the master, violating the design. Implemented PHP-free site broker core and shared versioned Unix-stream RPC (bounded 16 KiB frames, SCM_RIGHTS descriptor passing with CLOEXEC, strict typed messages and frame timeout). Broker uses one existing atomic Registry per site shared across independent channels; never opens worker-specified filesystem paths, validates file descriptors and metadata, rejects special files/write-only/O_PATH and hardlink aliases, supports issue/inspect/acquire/live/finish/revoke/cleanup. One lease per token across channels; channel disconnect revokes uncertain active transfers rather than permitting replay. Unit fixtures exercise cross-generation descriptor transfer, two independent site namespaces, range completion across channels, duplicate acquisition denial, crash revocation and malformed frames. **Not yet wired to supervisor launch or worker HTTP/PHP adapter**; no claim of cross-generation live behavior. Next: opt-in inherited per-site broker channel in supervisor; shared worker adapter and storage budgets, policy-change semantics, managed deployment tests and final full gate. No CI yet, only closing gate planned. Master restart and multi-host distribution remain separate concerns; broker stores no raw filesystem path.


## Protected delivery — batch G: supervisor/worker broker integration (candidate)

Opt-in `shared_downloads=true` in master [[sites]] (isolated UID/cgroup required) creates one site broker independent of generations. New/restarted workers inherit a private stream descriptor, marked CLOEXEC and removed from environment before PHP. Standalone/local registry remains default; configured broker failure is fail-closed, never falls back. Existing grants survive a satellite restart or hot deploy while master lives, subject to original TTL/proof, pinned metadata, current worker feature/size/access policy. Explicit master restart invalidates state. Supervisor periodically cleans expired entries; broker holds site-wide anonymous data quotas 64 MiB/512 MiB and 256 tokens. Worker sends already-open descriptors, receives pinned copies, claims a single shared lease, checks liveness before/after reads and commits completion before final frame emission. IPC runs off Tokio executor via spawn_blocking; PHP issuance is synchronous on PHP worker. A cancelled transfer reports emitted partial bytes; dead channels revoke uncertain leases. No network-wide registry across separate masters; upstream proxy/load balancing is a separate site feature, not token replication. Old issued grants retain original authorization until TTL/revoke; changing mapping config alone is not retroactive revocation. This batch is uncompiled and unverified; real managed hot deploy fixture, quota/cleanup/security refinements and final gate pending.


### Managed generation acceptance fixture (candidate)

Extended existing base dual-public-ingress final regression (no extra benchmark or new CI run) with shared_downloads on the HTTPS site only: issue a normal and anonymous dynamic download before deploy; consume the first half of the normal file; publish a new generation and verify PID change, HEAD non-consuming, second half consumes token, generated bytes remain available, old grants can be revoked from new generation, and an unused token survives SIGKILL/restart of the worker. Copied URL without proof denied, consumed URL denied, other site unchanged. No extra crate needed for frame polling. Broker admission now precedes inspect. Tests not yet executed. Current limitation: master lifetime only; separate hosts require shared infrastructure or sticky origin routing, not automatic replication. Remaining: final operational audit and security/limits review before grouped full regression and fixed-original benchmark.


## Protected delivery — batch H: final candidate and full gate requested

Operational hardening: per-token successful acquisition budget = max_downloads + 128 (includes cancelled/partial ranges; invalid credentials do not consume it), impossible byte accounting revokes grant, expired/revoked broker leases pruned on channel requests, local stream checks liveness after read and checks final completion, metadata revalidated after static response construction. Direct private and ghost responses enforce private/no-store, no-referrer, nosniff and strip filesystem-derived validators after custom response policy; conditional cache validators ignored. Optional existing worker structured logging emits fixed download_issued / download_authorized / download_denied / download_consumed / download_revoked events without raw token, proof, filename or query; normal access telemetry records body outcome. No global log ownership retained. Audit is not a client-storage receipt. Added retry/invalid accounting unit tests and hostile referrer-policy integration test. Existing per-site ingress controls still apply. Shared broker is opt-in with isolated cgroups, no cross-master replication; in-flight buffers cannot be recalled, current authorization remains valid until TTL/revoke. Final full regression and paired benchmark requested against original 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db. **Pending actual CI and benchmark results, not signed off.** Final docs/sign-off only after green; later dedicated security hardening macroarea remains planned.
