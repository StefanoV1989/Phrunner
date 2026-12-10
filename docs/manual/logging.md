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


## Logging batch B — protected Prometheus metrics (candidate)

Optional `[logging] metrics=true` (bool default false) starts a generation-specific private Unix socket `m-PID-random.sock` inside the logging directory, mode 0600. No public HTTP route, no TCP listener, same worker UID/root access only. `curl --unix-socket /absolute/path/m-...sock http://localhost/metrics`; select the exact live generation; socket path must fit OS Unix path limit, socket removed on graceful runtime drop (crash can leave stale files). Bounded 16 concurrent scrapes, 4096-byte request cap, 2s deadline, only GET /metrics HTTP/1.0/1.1, no app invocation. Fixed-cardinality metrics for started/finished/cancelled/active requests, response status class, body bytes/errors, dropped records, write errors, slow count, native admission usage and cumulative request-duration histogram (seconds). Counters reset on worker generation, scrape is a non-transactional atomic snapshot. No IP/URL/request IDs as labels; no external services required. Metrics currently require configured logging; independent metric-only mode, master/management/runtime error events, retention across generations, rotation/saturation tests and final manual remain. First grouped checkpoint verifies batches A/B; no benchmark yet.

```toml
[logging]
directory = "/var/log/saker/example-site"
metrics = true
```


## Logging batch C — metric-only mode, generation retention and runtime events (candidate)

A/B full [checkpoint](https://github.com/StefanoV1989/Phrunner/actions/runs/48542912013) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48542912135) green. `[logging] access_log` bool default true; false requires metrics=true and creates no JSONL or writer thread, still records counters/request IDs. `history_files` integer 0..1024 default 16 limits closed generated JSONL files across worker generations when logging starts or rotates, separate from per-generation keep_files. Live current files protected by flock; retention lock nonblocking, concurrent maintenance can defer cleanup to next start/rotation. Scan at most 4096 directory entries; only exact generated name, regular worker-owned 0600-style single-link files, no symlinks; retain newest by mtime, ignore locked files. Dedicated directory per site required, not tamper-proof against same worker UID; historical files beyond cap may remain until next maintenance; no deletion of unrelated files or stale sockets. Runtime fixed event codes worker_started, worker_stopped, php_execution_failed and persistent_generation_unavailable, no raw error strings/credentials; failures correlated by request ID and runtime_failures_total counter. Worker thread shutdown precedes writer drain. PHP user-generated warning/error message text and startup diagnostics remain existing separate stderr/PHP logging, not claimed redacted. Test metric-only and lifecycle added. Ordinary push; native validation pending. Master management and further stress tests next, no benchmark until area closure.


## Logging batch D — optional master/management audit (candidate)

Master top-level `audit_log = true` (default false) emits bounded structured `SAKER_AUDIT` JSON lines to stderr, intended for systemd/journald or an external supervisor's protected rotated sink. Supervisor queue 1024, dedicated writer thread, dropped-record summary at exit; lifecycle, worker start/exit/restart, catalog and deployment accepted/rejected with configured site/PID/generation only. Management commands with MASTER_TOML first argument record fixed command and success/failure (not CLI arguments, secrets, paths or raw error messages); invalid/unreadable configs cannot opt in. Existing diagnostics remain unchanged, not guaranteed redacted. Offline commands without master config not included. No per-request disk I/O or audit work on dispatcher path. External retention required for stderr; blocked stderr can delay audit drain on shutdown. Worker retention now takes directory flock around creation and scan, preserves active locks, tests old files, symlinks and unrelated files. C/D candidate, next checkpoint will cover integration; no benchmark yet. Remaining ACME request log, effective IP on denied ACL/rate and rotation/saturation/management tests before closure.


## Logging batch E — correlated PHP diagnostics and expanded tests (candidate)

Telemetry now captures effective IP even on ACL/rate rejection after successful trusted identity validation; malformed trusted headers still leave effective IP null. Reserved worker ACME requests receive request IDs and access records without logging tokens and use actual socket IP only; master-handled ACME/redirect and pre-HTTP failures remain outside worker request scope. `[logging] redact_php_diagnostics` bool default true when logging is configured: request-scoped native SAPI log_message callback counts diagnostic messages without copying raw text, emits fixed php_diagnostic event with count and request ID, increments saker_php_diagnostics_total; false retains existing raw stderr diagnostic output in addition to structured count. No telemetry config retains existing PHP behavior. Native request execution failure (including non-streaming script failure) correlated separately. Explicit PHP file logging, application stdout/body, direct native stderr, pre-request startup/persistent bootstrap and master existing diagnostics remain outside this redaction boundary; do not claim all output sanitized. ABI fields updated together in Rust/C. Tests cover queue saturation deterministically, rotation with tiny test cap, closed history versus live locks, PHP request ID/diagnostics, denied effective identity and master lifecycle audit. Full C–E checkpoint requested; final benchmark deferred until checkpoint green and any remaining operational coverage review. Manual consolidation mandatory after closing benchmark.


## Logging batch F — final coverage and closing gate (candidate)

C–E passed [full regression](https://github.com/StefanoV1989/Phrunner/actions/runs/48576456175) and [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48576456297); no benchmark requested then. Final batch emits structured master HTTP policy audit events for completed ACME challenge, HTTPS redirect and parsed invalid policy responses when audit_log=true: known site, status, actual socket peer IP, elapsed microseconds, write success, fixed event name; never raw path/query/challenge token or headers. Application handoff is not duplicated; unknown/unclassified hosts, TCP/TLS failures before classification, timed-out policy requests and standalone challenge responder remain outside these events. No public metrics exposure. Audit tasks are drained/dropped before the audit writer closes. Bodyless HEAD/1xx/204/304 responses are correctly completed in telemetry without counting discarded bytes; tests cover cancellation before response, response drop, complete bodies and HEAD. Dual ingress tests now require successful/rejected management audit, site deployment audit and policy HTTP statuses. Rotation/retention, bounded queue, native redaction, effective IP and metrics-only were already tested in the previous green checkpoint. This final candidate requests the full functional/security gate plus original immutable PHP benchmark (4f446dc7006d7b8d6c10e1817e3bbeecc186c3db). Do not close until both are green and manual consolidated. Remaining release audit: feature-on throughput, longer soak, privacy/retention policy and external journald/operator deployment; logs are operational diagnostics, not tamper-proof or guaranteed lossless.


### Closing gate correction — master redirect ownership

The first closing gate [48584067450](https://github.com/StefanoV1989/Phrunner/actions/runs/48584067450) failed during the PHP-free master build with Rust E0382: the port-443 branch moved the classified host String before the new audit event borrowed it. Public CLI [48584067461](https://github.com/StefanoV1989/Phrunner/actions/runs/48584067461) passed. The benchmark never ran. Build redirect Location from borrowed host/path, preserving exact standard/nonstandard port and query behavior, and add a focused master unit test for both ports and host availability after formatting. Re-request the full closing gate against unchanged original baseline 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db; no scope reduction or threshold changes. Macroarea remains open until regression/benchmark and consolidated manual sign-off pass.
