# Static HTTP (candidate)

[Manual index](README.md)


## Static HTTP batch A — candidate, not yet CI-verified

Native static GET/HEAD now has weak metadata ETag (device/inode/size/mtime/ctime incl nanoseconds, not content hash), Last-Modified (whole seconds, omit future/unavailable), If-None-Match weak list/wildcard with precedence over If-Modified-Since, 304 no body, Cache-Control/Expires, single byte ranges and 206/416, conservative If-Range date support (exact Last-Modified and >=60s older than current response time), weak If-Range never matches, HEAD ignores Range, invalid/multipart/unknown range ignored (full response). Optional worker [static] cache_max_age integer 0..31536000 seconds default 0 (no-cache; HTML always revalidate). Nonzero max-age for other approved static types; beware long TTL on non-fingerprinted URLs. Not a response cache; PHP responses unaffected. Existing openat2/no-symlink path restrictions, nosniff, 16MiB full resource cap (even range/HEAD in this initial batch), request admission and payload ownership preserved; bounded read exact selected bytes and metadata consistency check. Extend built-in explicit MIME list (TTF, OTF, BMP, TIFF, WAV, FLAC, M4A, OGA, OGV, webmanifest). No arbitrary MIME extensions yet. No new public CLI. Static-only sites need no PHP. Change worker config via restart or approved new revision. Tests added before existing regressions, not launched until batch checkpoint. Next compression/precompressed variants with representation-specific validators and streaming, custom MIME/index/listing/SPA; preserve PHP baseline. No full CI per commit.

Example worker configuration (root must already exist with a public subdirectory):

```toml
[server]
listen = "127.0.0.1:8080"
[application]
root = "/var/www/htdocs/example.test"
[static]
cache_max_age = 3600
```

Use immutable/fingerprinted assets for long cache lifetime. ETags are weak and may expose file metadata; not an integrity or authorization mechanism. Date validators are second-resolution and not proof of byte identity. If-None-Match is preferred; If-Range with weak or unknown tag results in 200. Example: curl -H 'Range: bytes=0-99' http://127.0.0.1:8080/asset.txt. Existing unknown/forbidden files and symlinks remain inaccessible. Large-file streaming and compression are future batch work. Test: tests/static_http.py and src/static_http.rs. Candidate, CI not yet run.

## Static HTTP batch B — large files and compression (candidate)

Replace 16 MiB buffered static-file limit with configurable [static] max_file_mib=1024 (integer 1..16384; applies to source and selected sidecar, over-limit 404) and stream_timeout_seconds=900 (30..3600). Small selected bodies <=64 KiB remain buffered; larger GET/range streams use the pinned file descriptor, one demand-driven 64 KiB blocking pread at a time, metadata checked before/after each read, no unbounded producer or whole-file allocation; keep admission in the stream and every retained Bytes owner. Deadline checked on read/poll and in-flight read timeout; not a guarantee of interrupting a client whose connection stops polling or a blocked filesystem syscall. Mid-transfer mutation/error terminates the body, no PHP fallback; atomic deploy replacement recommended. HEAD/304 avoid file reads except dynamic compressed HEAD computes the length.

[static] gzip=false and brotli=false (bool opt-in independently), precompressed=true (bool; only considered for enabled coding). Negotiate Accept-Encoding q=0..1, explicit over wildcard, absent prefers identity, ties br then gzip then identity; duplicates use minimum q. For GET with Range, choose identity when acceptable, otherwise negotiate full encoded response (no encoded range). If no acceptable available coding return 406 no-store. Static textual/JSON/manifest/WASM/SVG types only, no already compressed media, PHP or arbitrary upstream response compression. Vary: Accept-Encoding for enabled negotiation, including 304, representation-specific weak ETag (source metadata, coding, encoder revision or sidecar metadata), Last-Modified includes fresh sidecar mtime. Precompressed .br/.gz are sibling internal openat2 regular files of an existing allowed original, within cap, nonempty, mtime >= original and not future; no direct suffix serving, symlink, or missing original. Freshness is a timestamp heuristic, not proof of equivalent bytes; trusted deployment must generate and update matching sidecars atomically. Stale/missing/ineligible falls back to bounded on-demand encoding (256 B..1 MiB, fixed gzip level 4, Brotli quality 4 window 22; at most 4 encoders per process, nonblocking admission), otherwise another acceptable coding/identity. No large dynamic compression yet. At saturation with no acceptable alternative return 406. No PHP response compression; evaluate separate explicit safe policy later. No new CLI. Changes via worker restart/approved revision. Tests add actual decoding/HEAD/304, q values, stale and symlink sidecars, denies, range, >16 MiB stream, slow reader admission and disconnect recovery. Batch A/B unverified until checkpoint; remaining static index/directory/SPA/custom MIME and final baseline. No macroarea benchmark yet.

```toml
[static]
cache_max_age = 3600
max_file_mib = 1024
stream_timeout_seconds = 900
gzip = true
brotli = true
precompressed = true
```

Use e.g. `gzip -k asset.js` and `brotli -k asset.js` during a trusted asset build; publish matching original and sidecars together and keep original mtime no newer than sidecars. Browser requests negotiate encoding automatically. Inspect with `curl -I -H 'Accept-Encoding: br' http://127.0.0.1:8080/asset.js`. Test source: tests/static_stream_compression.py, src/static_http.rs. The earlier 16 MiB note is superseded by max_file_mib.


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
