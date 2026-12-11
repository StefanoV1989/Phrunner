# Load balancing (candidate)

[Proxy manual](proxy.md)


## Load Balancing — implementation candidate, batch A

Reverse Proxy closed at effdaf6 with mandatory manual sign-off. New route-local `[[proxy.routes.upstreams]]` arrays (2..8 members, <=64 total endpoints/site including single routes), mutually exclusive with singular address/host/tls/ca_file; existing single route config unchanged. Per-member endpoint IP/Host/TLS/CA uses existing pinned restrictions and root-protected managed CA validation. `balance` round_robin default or weighted_round_robin; member weight 1..100 (must be 1 for round_robin), smooth weighted selection under bounded short mutex; no client routing choice. `max_fails` 1..10 default2, `fail_timeout_ms` 100..300000 default10000; consecutive observed upstream connection/header failures quarantine member, after cooldown single half-open probe, stale completions cannot undo quarantine. Optional `failure_statuses` unique subset 502/503/504, default empty, forwarded unchanged but count against selected member. No active probes, no body error or client upload/cancellation health penalty, no cross-generation health sharing. One selected member per request/tunnel, absolutely no replay (even before send, initially); failing request gets existing error, subsequent requests avoid quarantined member, all unavailable 503 Retry-After: 1. Dedicated pool per member (existing pool_idle_per_route limit applies per member, <=64*8 idle); global proxy admission unchanged. No automatic session stickiness. WebSocket/SSE pinned for lifetime, health evaluated at handshake/headers. Unit tests weighted selection, half-open exclusivity and stale completion. Candidate; no native regression requested until whole macroarea complete. Next: integration distribution, failure, recovery, managed, stream and no-replay tests and review.

```toml
[proxy]
pool_idle_per_route = 2
[[proxy.routes]]
prefix = "/api/"
balance = "weighted_round_robin"
max_fails = 2
fail_timeout_ms = 10000
[[proxy.routes.upstreams]]
address = "127.0.0.1:3000"
host = "backend.example"
weight = 3
[[proxy.routes.upstreams]]
address = "127.0.0.1:3001"
host = "backend.example"
weight = 1
```


## Load Balancing — batch B: real distribution, safe failure and recovery (candidate)

Half-open attempts discard idle sockets and connect freshly. Configured 502/503/504 passive failure statuses are forwarded without replay and their connections not reused. WebSocket health records valid handshake, transport/protocol failures and opted-in refusal status; ordinary non-101 refusal otherwise indicates reachable upstream (client still receives 502 per existing policy). Fix local protocol variable shadowing selection token. Real integration tests verify equal and 3:1 weighted distribution, route-local health, all unavailable 503/Retry-After, passive recovery, connection refusal and an upstream that commits a POST then closes without headers (no replay). Negative config checks for weights, duplicate/mixed endpoints, invalid status and unapproved remote; existing managed dual-ingress tests exercise balanced routes before and after independent hot deploy. Existing single proxy, TLS, SSE, WS regressions remain mandatory. No native midpoint requested. At closing gate all tests and original paired benchmark must pass; feature-on load/soak and active health checks, sticky sessions and upstream retries are outside current approved simple balancing scope. No claim of verified functionality yet.
