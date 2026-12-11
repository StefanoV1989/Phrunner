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
