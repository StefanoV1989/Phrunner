# HTTP access policy (candidate)

[Manual index](README.md)


## HTTP access batch A — IP policy, trusted identity and request rate (candidate)

Worker `[access]` optional: `allow`, `deny`, `trusted_proxies` arrays of up to 256 IPv4/IPv6 addresses or canonical network CIDRs each, default empty; deny wins, nonempty allow requires match, empty allow otherwise permits. IPv4-mapped peers normalized; use IPv4 range notation; zero-prefix allowed for ACLs but not trusted proxies. `forwarded` enum `off` (default), `x_forwarded_for`, `cloudflare`; non-off and nonempty trusted_proxies require each other. Only actual trusted socket peers may supply one consolidated header; XFF bounded to 2048 bytes/32 plain IPs, walk right to left stopping at first untrusted hop; all-trusted/missing/malformed/duplicated/Connection-nominated rejected 400. Cloudflare mode trusts only configured direct peers and one plain CF-Connecting-IP; operators must keep CIDRs current and restrict origin ingress, no automatic provider trust. Untrusted claims ignored. Real transport remains scheme authority (forwarded scheme not implemented yet). Active policy sets PHP REMOTE_ADDR to effective client, REMOTE_PORT=0 for forwarded identity, suppresses raw identity/forwarding headers from CGI; when no policy is configured the existing legacy CGI header behavior remains, never used by Saker for access decisions. Existing ACME HTTP-01 reserved responder intentionally exempt from site access policy. Access runs before SakerFile, static, cache, PHP, 403/400 no-store. Optional `[access.rate]` per site per effective IP token bucket `requests_per_second` and `burst` required integers 1..100000; `max_clients` default 16384, 64..262144 divisible by 64. 64 randomized shards, fixed per-shard capacity, idle cleanup at capacity once/sec after max(60s, burst/rate); full or contended shard returns 503 rather than evict active client/bypass; exhausted bucket 429 Retry-After:1, no-store. No queue or external service. Limits are process-generation-local, reset on restart, not distributed or aggregate across overlapping revisions. No lock/clock/map on disabled path. Site-wide only; later path-specific rules, actual TCP limits, concurrent HTTP streams, trusted scheme, Basic Auth, headers, errors, hotlink and bandwidth remain pending. Config restart/approved worker revision. Added unit and integration tests; ordinary push, native checkpoint not yet run.

```toml
[access]
allow = ["192.0.2.0/24", "2001:db8::/32"]
deny = ["192.0.2.15"]
# Only if an administrator-controlled proxy really appends client IP:
# trusted_proxies = ["10.0.0.10"]
# forwarded = "x_forwarded_for"

[access.rate]
requests_per_second = 20
burst = 40
max_clients = 16384
```

Remove the table or use empty ACLs to restore default behavior. Rate limiting is independent of concurrent request admission and TCP connection limits. Do not trust private networks indiscriminately. Check with the existing worker --check-config command; deploy a new approved worker revision or restart. Use a narrow trusted proxy list; the proxy must overwrite untrusted headers or append the observed sender address. No credentials or client identity logging is added.


## HTTP access batch B — TCP admission (candidate)

Optional `[access.connections]` with required integer `max_total` 1..65536, `max_per_ip` integer 0..max_total default 0 (off). Bounds actual accepted TCP sockets per site process/generation, not HTTP requests; shared across dual HTTP/HTTPS ports, actual socket peer IP (not forwarded identity), IPv4-mapped normalized. A lease follows socket through TLS handshake, keepalive and HTTP/2; release on failure/close. Global semaphore and optional 64 sharded active-IP maps bounded by active socket count, no queue; overload/contended shard closes new socket before HTTP/TLS handshake (not HTTP 429). TCP limit does not replace existing max_inflight PHP/static admission; HTTP/2 stream-specific policy and bandwidth remain separate. Managed handoff limit applies after master classification/descriptor transfer, before worker TLS; master classifier retains its existing bound, not a host-wide connection quota. Direct HTTP uses limited listener only when configured; direct TLS configured path uses bounded native handshake listener (128 pending, 5s) with same Rustls cert/expiry and ALPN H1/H2, while disabled path keeps existing axum-server. Across old/new generations limits are independent; no shared global quota or proxy-identity per TCP connection. Config restart/revision. Tests include direct HTTP/TLS keepalive and handshake lease, unit mapped IPv4 and global exhaustion; managed handoff tests existing, explicit enabled-policy managed coverage still required. Batch A/B checkpoint requested, no benchmark until macroarea closure. Trusted scheme, stream limits, Basic Auth and response policies remain.

```toml
[access.connections]
max_total = 1024
max_per_ip = 32
```


## Access batch C — Basic Authentication, concurrent HTTP admission and trusted scheme (candidate)

A/B exact commit `dc29e94af420fafd5d85961721fa507f13919187` passed [full checkpoint](https://github.com/StefanoV1989/Phrunner/actions/runs/48515960804) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48515960793); paired benchmark intentionally skipped. C adds administrator-owned optional `[access.basic_auth]`: `realm` 1..128 printable ASCII except quote/backslash; `max_verifications` 1..16 default 4; `[access.basic_auth.users]` 1..128 ASCII usernames 1..128 no colon/space, values fixed Argon2id PHC v19 m=19456,t=2,p=1, 32-byte output and >=16-character encoded salt. Generate offline, never put plaintext in TOML; protect config as administrator-owned, site group readable only where necessary. HTTPS actual transport required (403 without challenge on HTTP); forwarded scheme never authorizes Basic. All site routes, before cache/rewrite/PHP; reserved ACME challenge excepted. 401 with WWW-Authenticate on missing/wrong credentials, 400 duplicate/nominated authorization, 503 saturated verification. Blocking pool with semaphore; unknown user performs dummy verification, no credential logging, consume Authorization instead of forwarding to PHP. Disable internal response cache and enforce private,no-store on authenticated responses. No path-specific Basic yet (site-wide avoids rewrite bypass). `[access.requests]` max_total 1..65536, max_per_ip 0..max_total default 0; site-generation active HTTP request admission including H2 streams, per effective client IP; 429/no-store/Retry-After 1 if full, lease through response body polling/drop; not an H2 SETTINGS per-connection cap, nor a guarantee that kernel socket buffers are drained; PHP work still governed by native admission after disconnect. `[access] forwarded_scheme` bool false; requires configured trusted identity mode, reads one strict X-Forwarded-Proto http/https only from trusted peers with validated identity, malformed/missing/duplicate/nominated 400. Effective scheme for PHP HTTPS/REQUEST_SCHEME and cache separation, not TLS or Basic Auth authority. Proxy must overwrite scheme, operator must protect proxy-origin path. No raw forwarding in PHP with active identity policy. New dependencies argon2/base64/http-body, tests added. Ordinary push only, no native test/benchmark yet for C. Actual H2 per-connection settings and enabled managed TCP coverage remain, as do scoped policies, headers, error pages, hotlink and bandwidth.

Example (replace hash with actual PHC generated offline; placeholder is intentionally not a valid configuration):

```toml
[access.basic_auth]
realm = "Private"
max_verifications = 4
[access.basic_auth.users]
admin = "<ARGON2ID_PHC_HASH>"
[access.requests]
max_total = 256
max_per_ip = 16
```


## Access batch D — administrator response headers and error pages (candidate)

Optional top-level `[response.headers]` static header map and `[[response.routes]]` with canonical slash-terminated prefix and `[response.routes.headers]`. Up to 32 headers per map, 32 route prefixes, 4096 bytes per value; names case-insensitive, duplicate rejected. Apply site defaults then matching original normalized URL prefixes shortest-to-longest. Restricted security header/CORS allowlist, static CORS origin exact HTTP(S) origin or *, no credential enablement, no automatic preflight; HSTS only on actual TLS, nosniff cannot be disabled. Framing/hop-by-hop/Set-Cookie/identity/arbitrary fields rejected. Cache-Control only no-store or private, no-store and cannot replace existing no-store. Application cache stores original response before decoration; no authorization change. `[response.errors]` maps status string 403/404/405/406/413/429/500/502/503/504 to administrator-protected UTF-8 HTML file (relative to config directory, outside application root, regular 1..65536 bytes, not group/world writable, owner root or worker effective uid). Load once at startup, no PHP or runtime file lookup, preserve original status and relevant headers e.g. Retry-After, correct HEAD content length, no-store/nosniff/default restrictive CSP. Do not replace PHP-generated responses or cached PHP responses; unknown host and reserved ACME responder not decorated. Operator may set CSP for its custom page via custom headers. Restart/approved revision. Test fixtures added; C/D not yet native-verified. No final benchmark until hotlink/bandwidth and remaining coverage complete. Final manual consolidation after macroarea gate mandatory.

```toml
[response.headers]
X-Frame-Options = "DENY"
Strict-Transport-Security = "max-age=31536000"
[response.errors]
"404" = "/etc/sakerphp/errors/404.html"
[[response.routes]]
prefix = "/assets/"
[response.routes.headers]
Access-Control-Allow-Origin = "https://example.com"
```


## Access batch E — hotlink policy and per-response bandwidth pacing (candidate)

Optional `[access.hotlink]`: `prefixes` 1..32 unique canonical ASCII slash-terminated paths, `allowed_hosts` 1..128 exact DNS/IPv4 names (case-insensitive, no wildcard, ports ignored), `allow_missing` boolean false. Apply to matching original normalized path and rewritten path; reject missing unless explicitly allowed, malformed/duplicate/connection-nominated Referer or non-HTTP(S)/unlisted hosts with 403/no-store. Header is forgeable and privacy tools may remove it. Not authorization, not intended to protect sensitive content or arbitrary internal targets. Optional `[access.bandwidth] bytes_per_second` integer 1024..1073741824, per response body only, including static/PHP responses and custom error templates, no header-byte accounting. Pace actual encoded body bytes on demand, at most 16KiB or 0.1s quantum, no queue, no unbounded credit, preserve body length, trailers and HEAD semantics. First quantum immediate; timer is not an exact network bandwidth guarantee, kernel buffering and scheduling apply. Not aggregate per-IP/site bandwidth; independent simultaneous streams multiply allowance. Existing stream timeouts/admission still apply; choose rate consistent with large-file deadline. Both off unless configured; reserved ACME/unknown-host response unaffected. Restart/approved revision. C–E submitted to one functional checkpoint, no closing benchmark: actual HTTP/2 per-connection SETTINGS cap, enabled managed TCP coverage, Basic Auth PHP/cache/dual tests, default branded server errors and potential scoped security rules still require review/testing. Final documentation closure mandatory. Custom Cache-Control in D tightened to `no-store` or `private, no-store` only (not no-cache). No claim of verified performance.

```toml
[access.hotlink]
prefixes = ["/assets/"]
allowed_hosts = ["example.com"]
allow_missing = true
[access.bandwidth]
bytes_per_second = 1048576
```


## Access batches C–E verified; batch F HTTP/2 SETTINGS (candidate)

Exact C–E commit `f3c86f818d7b606f486c643bfa69773389e96552` passed [full functional/security/compatibility checkpoint](https://github.com/StefanoV1989/Phrunner/actions/runs/48518150044) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48518150011); logs confirm SAKER_HTTP_ACCESS_EXTENDED_OK, SAKER_RESPONSE_POLICY_OK and SAKER_HOTLINK_BANDWIDTH_OK, plus all unit tests. Benchmark intentionally skipped. Batch F optional worker `[server] http2_max_streams` integer 1..1024; omitted retains original Axum/axum-server behavior. Explicit value configures native HTTP/2 SETTINGS_MAX_CONCURRENT_STREAMS per connection across direct and managed HTTP/TLS/dual ingress, including h2 prior knowledge where supported. Separate from site/IP active request limits, not a quota on total lifetime requests. Configured serving path uses Hyper auto H1/H2, bounded 4096 connection tasks per worker, 30s H1 header read timeout and graceful draining up to 30s; existing TCP admission, handshake timeouts, Host/SNI and ACME remain. Direct TLS with this option uses bounded native TLS listener. Changes via restart/approved worker revision. No performance claim until final gate. Further tests and branded errors follow in same macroarea before final benchmark.

```toml
[server]
http2_max_streams = 64
```


## Access batch G — branded browser errors and policy integration hardening (candidate)

Default server-generated errors (400,401,403,404,405,408,413,429,500,502,503,504) use a self-contained HTML page with the existing approved unchanged Saker falcon mark when the request explicitly accepts text/html, without reflected URL, stack trace or version. Non-browser/default requests retain existing text/empty behavior. Preserve status and protocol headers (WWW-Authenticate, Retry-After, Allow), HEAD length, no-store/nosniff/CSP and no-referrer; no change to reserved ACME, malformed/unknown host or PHP-generated errors, configured custom HTML takes priority. Third-party PHP logo not bundled pending asset/license review; neutral Saker PHP branding. HTTP request lease now follows final decorated/paced response, not an intermediate body. Matched hotlink original/rewritten successful static/PHP responses now private,no-store and bypass internal cache to avoid shared-cache bypass. HTTP/2 cap tests read actual SETTINGS over ALPN on direct TLS and managed handoff; existing managed TLS test exercises TCP cap configured for one site and H1/H2 isolation. More explicit PHP authentication/cache and managed dual transport admission tests follow before final benchmark. Candidate code; no CI requested on F/G ordinary pushes.


## Access batch H — integrated security tests and macroarea performance gate (candidate)

Full C–E CI green, F–H final candidate adds opt-in HTTP/2 SETTINGS, browser error branding and end-to-end coverage. Direct TLS test checks actual advertised stream limit, PHP Basic Auth before cache (authorization stripped, no Age, unique nonces, no-store, unauthorized access rejected), PHP JSON 404 preserved despite configured custom 404 and HTML Accept, concurrent PHP request rejection/recovery. Managed TLS and isolated public dual tests check wire SETTINGS, shared HTTP/HTTPS TCP cap, release and unaffected other site. Built-in server errors preserve text for non-HTML requests and add no-store/Vary: Accept; browser errors retain status/protocol headers. Request leases survive final response decoration and pacing. PHP official logo omitted pending asset/license review; Saker mark used unchanged. Per-site access and auth, route-scoped headers/hotlink; aggregate bandwidth not claimed. Remaining release-level operational, stress, enabled-feature performance and security audit explicitly separate. This commit requests full functional/security/compatibility + immutable baseline `[benchmark]` once for this macroarea. Do not mark complete before both Actions and paired screen green and mandatory post-benchmark manual sign-off. No production readiness claim.
