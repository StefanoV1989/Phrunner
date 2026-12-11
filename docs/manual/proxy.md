# Reverse proxy HTTP/HTTPS (candidate)

[Manual index](README.md)


## Reverse proxy batch A/B — pinned HTTP/HTTPS upstream (candidate)

Optional `[proxy]` with `[[proxy.routes]]`, longest canonical slash-terminated normalized prefix after SakerFile and hotlink checks, before static/PHP/cache. Up to 32 routes. Required `address` literal loopback SocketAddr, port >=1024 and not worker listen port, `host` DNS/IPv4 name; no client-selected target, DNS resolution, redirect following, CONNECT, TRACE, Upgrade or automatic retry. Local upstream trust and firewall/tenant network isolation remain administrator responsibility; broader remote upstream allowlist to be designed separately. `tls` bool false; true requires `ca_file` protected explicit PEM trust store outside app (max 256 KiB/64 certificates); verified hostname/SNI, no insecure option. HTTP/1.1 upstream, one connection per request initially. Original encoded path/query preserved; rewrites only canonical URI-safe bytes, no prefix stripping. Inbound forwarding, Cloudflare, request ID and hop-by-hop/nominated headers stripped, outbound Host fixed, X-Forwarded-For/Proto rebuilt from validated identity/scheme, request ID from telemetry when enabled. Authorization default false per route, additionally existing PHP/SakerFile forwarding veto; Basic Auth consumes it upstream of proxy. Cookies/ordinary application headers preserved. Internal delivery headers stripped on both sides pending dedicated feature. Upstream response body streaming, no PHP response cache, no recompression, response status/body preserved, custom errors only server-generated. Bounded buffered upload initially (not yet streaming), max_request_mib 1..16 default 8; max_response_mib 1..1024 default 256; max_inflight 1..128 default 32; connect_timeout_ms 100..10000 default 3000; timeout_ms 1000..300000 default 30000 absolute from body receive through response, >= connect timeout. 413 upload limit, 408 upload deadline, 503 admission, 502 upstream failure/known body limit, 504 upstream deadline; after headers body limit/deadline aborts body rather than rewriting status. Permit and connection follow response body/drop. PHP entrypoints=[] enables PHP-free upstream/static site without Zend/DB pools initialized. Tests real local HTTP and TLS CA/hostname rejection, encoded path, headers, POST, upload cap and invalid remote address. Candidate checkpoint only; no benchmark yet. Remaining: streaming upload, upstream connection pooling, SSE with bounded idle/total lifetime, WebSocket, further request-smuggling/timeout/cancellation tests, remote pinned upstream policy, managed validation and final benchmark/manual sign-off. Load balancing and protected internal delivery remain separate milestones.

```toml
[php]
entrypoints = []
[proxy]
max_inflight = 32
[[proxy.routes]]
prefix = "/api/"
address = "127.0.0.1:9000"
host = "backend.example"
```


### Reverse proxy A/B checkpoint correction

[Regression 48681395942](https://github.com/StefanoV1989/Phrunner/actions/runs/48681395942) stopped during worker release compilation (E0505: normalized Cow path borrows request URI while forwarding transfers request ownership). [Public CLI 48681396004](https://github.com/StefanoV1989/Phrunner/actions/runs/48681396004) passed. Own the normalized path only inside the matched proxy branch before moving the request; existing encoded target and original routing/security checks unchanged, no additional allocation on unmatched or disabled PHP/static paths. Re-run the same functional checkpoint, no benchmark or scope/threshold change. A/B remains candidate until the integration tests actually execute successfully.


## Reverse proxy batch C — streaming upload and bounded upstream keepalive (candidate)

A/B passed [regression](https://github.com/StefanoV1989/Phrunner/actions/runs/48687952017) and [CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48687952123), with SAKER_REVERSE_PROXY_OK and header_boundary confirmed. New per-route `stream_upload=true` (default false) streams body frames under same request cap/deadline, no full-body allocation, known oversize rejected before connection; chunked/unknown-length overflow or timeout can occur after partial delivery, never retry or promise rollback. Buffered default retained. Upstream early response may precede complete upload; incomplete connection discarded. `pool_idle_per_route` 0..8 default 0, `pool_idle_timeout_ms` 1000..60000 default 15000; pool private to route/site/generation, <=32*8 idle plus <=128 admitted requests, no cross-route sharing, no lock across await, expiry reaped about every second, sender readiness checked before reuse. Only fully consumed HTTP/1.1 responses without close and completed upload return connection; cancellation, body limit, protocol errors and deadlines close it. Stale sender can be replaced only before sending; never retry after send_request (including safe methods). Pool disabled sends Connection: close. Both optional features independent. Ordinary push; next grouped checkpoint includes tests and SSE. No benchmark until macroarea closure.


## Reverse proxy batch D — live SSE and streaming/keepalive integration (candidate)

Per-route optional `sse_max_duration_ms` 1000..3600000, with `sse_idle_timeout_ms` 100..120000 default 15000 and <= total. Only GET 200 with upstream Content-Type text/event-stream (case-insensitive, optional parameters) receives extended lifetime after headers; initial connect/upload/header deadline unchanged. Stream frames immediately; reset idle deadline on nonempty data, keep max_response_mib cap, no-store, no server cache or SSE connection reuse. Other responses retain ordinary absolute deadline. Timeout/limit after headers aborts body, not a fabricated second status. No automatic reconnection; application/client owns Last-Event-ID/retry behavior. Demand-driven timers include slow downstream backpressure; no unbounded buffering. Tests exercise separate actual upstream TCP connection IDs, reuse and idle expiry, cross-route isolation, partial chunked/fixed upload before client finishes, finite SSE and idle abort/recovery. Combined C/D checkpoint requested, no benchmark. Still to implement WebSocket, pinned authorized remote upstreams, more abuse and managed deployment tests, final benchmark and documentation sign-off.


### C/D checkpoint correction — deterministic early upload rejection

[Regression 48692161323](https://github.com/StefanoV1989/Phrunner/actions/runs/48692161323) compiled successfully but stopped in tests/reverse_proxy.py: Python http.client attempted to send a known oversized body after the proxy intentionally rejected its Content-Length before reading/uploading, resulting in BrokenPipeError during sendall. [CLI 48692161331](https://github.com/StefanoV1989/Phrunner/actions/runs/48692161331) passed. Correct the test to send only headers and read/require HTTP 413 and its body, assert the upstream POST handler was not reached and verify a subsequent legal upload succeeds. Add the analogous streaming-mode header rejection test. No production code changes or weakening of the upload cap, no swallowing BrokenPipe as success. Retry same functional checkpoint; streaming/pool/SSE tests still require actual execution. No benchmark yet.


### Cross-macroarea correction — atomic master audit framing

[Regression 48693185670](https://github.com/StefanoV1989/Phrunner/actions/runs/48693185670) compiled and passed SAKER_REVERSE_PROXY_OK, SAKER_REVERSE_PROXY_STREAM_OK and the proxy header unit test, then failed in simultaneous public HTTP/HTTPS routing when a SAKER_AUDIT line could not be parsed as JSON (JSONDecodeError). The raw malformed line was not captured; source review found a concrete framing race: writeln! may issue separate writes for prefix, JSON and newline, and stderr locks only serialize threads within one process, not inherited descriptors or merged stdout. Construct a complete bounded record <= Linux PIPE_BUF and use a single libc write (retry EINTR only; count short/error writes as dropped); same framing for drop summary. Add concurrent pipe stress with 800 records and oversize rejection; retain strict existing integration audit assertions. This removes split audit writes, not a guarantee against external collectors or arbitrary third-party partial diagnostic writes, disk failure or loss. CLI passed. Re-run full functional checkpoint because the failure was managed integration; no benchmark and no new proxy feature in this correction. Prior Logging sign-off remains historical; this correction is documented and requires verification.
