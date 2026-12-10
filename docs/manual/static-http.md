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
