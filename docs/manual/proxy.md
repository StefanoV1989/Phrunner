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
