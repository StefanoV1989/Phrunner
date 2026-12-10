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
