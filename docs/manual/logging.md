# Logging and metrics (candidate)

[Manual index](README.md)


## Logging and metrics batch A — structured access events (candidate)

Optional top-level `[logging]` table: required `directory` pre-existing private worker-owned directory (no group/world mode bits, outside application root, config-relative path); `queue_capacity` 64..65536 default 4096; `max_file_mib` 1..1024 default 32; `keep_files` 1..32 default 4; `slow_ms` 0..3600000 default 0 disabled. Dedicated writer thread, bounded nonblocking enqueue; per-generation exclusive 0600 JSONL files `access-PID-random-index.jsonl`, pinned directory fd, rotate before cap, delete oldest of this generation only. Operator must retain/clean historical generations separately; not tamper-proof against worker UID, no cross-generation quota. Disk/rotation failure disables further writes and increments counters, HTTP continues. Graceful shutdown joins writer after request runtime teardown; filesystem stalls may delay drain. Generated request ID (random 128-bit generation + counter), replaces inbound X-Request-ID and sets response header and PHP SAKER_REQUEST_ID when enabled. Events include timestamp, standard method or OTHER, socket peer, effective IP if validated, actual transport, response status, bytes yielded by body (not wire delivery), duration through body completion/drop, complete/cancelled/body_error and slow flag. No URL/path/query, headers, credentials, cookies, request or response bodies logged. Effective IP can be null on early rejection; peer still present. Reserved ACME handler and master/pre-HTTP transport events not included yet. Atomic request/status/byte/active/drop/write-failure counters internal; protected metrics exposure, runtime/management events, rotation retention across generations and more tests follow. Disabled path no ID, clock, queue or I/O. Config restart/revision. Candidate ordinary push only, no native CI until grouped checkpoint.

```toml
[logging]
directory = "/var/log/saker/example-site"
queue_capacity = 4096
max_file_mib = 32
keep_files = 4
slow_ms = 1000
```

Create the directory outside the app tree with owner matching worker and mode 0700. Do not put the log directory inside public. Retain and remove old generation files with an administrator-approved external retention process. Example source-reviewed; integration tests pending.
