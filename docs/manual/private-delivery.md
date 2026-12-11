# Protected internal file delivery (candidate)



## Protected internal file delivery — batch A (candidate)

Load Balancing verified and separately documented. Initial native implementation `private_delivery` table, 1..16 named mappings to disjoint existing directories relative to application root, outside public tree; no public URL location or symlinks. `allow_php` false default, `max_file_mib` 1..16384 default1024, `stream_timeout_seconds` 30..3600 default900, `max_inflight` 1..128 default16 separate admission. PHP completed HTTP 200 may return `X-Saker-Internal: mapping/relative-file` to authorize GET/HEAD; duplicate/malformed targets fail closed; path ASCII segment restrictions, normalized protected-path rules, no PHP-like files, pinned directory/openat2 confined regular file and nlink==1; use already-open descriptor for bounded static range/HEAD streaming, attachment octet-stream/nosniff/private no-store, no compression; discard originating body/headers, transfer request lease and apply site response policy/pacing. Strip internal control headers from client CGI and PHP responses, never cache control responses; PHP cache bypass site-wide when allow_php enabled to ensure authorization executes for every request. PHP flush cannot authorize delivery, rejected. Legacy X-Accel-Redirect header stripped, not interpreted. Existing deployment trust assumptions for private roots/hard links/mounts remain; not a sandbox against malicious OS-level tenant code. Candidate, not verified; proxy opt-in integration, end-to-end tests, security review and final full gate remain. No intermediate native regression.

```toml
[private_delivery]
allow_php = true
max_file_mib = 1024
max_inflight = 16
[private_delivery.mappings]
files = "private/downloads"
```

PHP after its own access check: `header('X-Saker-Internal: files/report.pdf');` then return HTTP 200 without flushing. Not a public URL or user-supplied absolute path. Do not echo request parameters into the directive without application authorization.
