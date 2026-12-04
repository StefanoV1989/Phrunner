# Current status — 2026-12-04 (JST)

## Verified P0
- [Run 47103531145](https://github.com/StefanoV1989/Phrunner/actions/runs/47103531145), commit 532a9fc: PHP 8.5.13 ZTS SDK, Rust release, packaging, OPcache, HTTP headers/cookies, JSON/form POST, concurrent isolation, denied paths, atomic hot edit passed. Old 16-slot queue produced non-success responses at c=25; invalid measurement.
- [Run 47151194545](https://github.com/StefanoV1989/Phrunner/actions/runs/47151194545), commit 027db3e: ALL steps successful, including 100-client /slow regression and all 20 error-free uncached ping samples. [Verified Linux package](https://github.com/StefanoV1989/Phrunner/actions/runs/47151194545/artifacts/15749066276). [Raw benchmark artifact](https://github.com/StefanoV1989/Phrunner/actions/runs/47151194545/artifacts/15747689679).
- Four PHP threads, four 3-second samples per concurrency, OPcache enabled, no response cache. Minimal demo, NOT Ariel or Laravel. Historical benchmark (RPS and latencies are medians):

| C | RPS | p50 ms | p95 ms | p99 ms |
|---:|---:|---:|---:|---:|
| 1 | 6208.55 | 0.155 | 0.202 | 0.229 |
| 10 | 23474.95 | 0.308 | 0.596 | 0.835 |
| 25 | 26297.26 | 0.868 | 1.309 | 1.708 |
| 50 | 26237.40 | 1.784 | 2.271 | 2.655 |
| 100 | 26159.08 | 3.800 | 4.365 | 4.768 |

P0 initial acceptance achieved for tested scope. Not production-ready, not proven leak-free, no database pool.

## Verified historical paired benchmark (now archived)
[Run 47152954530](https://github.com/StefanoV1989/Phrunner/actions/runs/47152954530) succeeded, commit 1e2e30c. Synthetic same-runner fixture, PHP 8.5.13, four execution slots, c=25:
| Case | PHrunner RPS | FPM RPS | Workerman RPS |
|---|---:|---:|---:|
| ping | 51528.14 | 15310.69 | 188875.01 |
| route172 | 42900.22 | 15221.56 | 188110.04 |
| route5000 | 5960.54 | 4682.76 | 190731.92 |
| middleware | 52021.74 | 15026.66 | 191162.72 |
Workerman caches generated catalogs; isolated modes rebuild. Not Ariel/Laravel and not directly comparable to prior different runner.

## Current work — MySQL native pool foundation
User approved revised scope on 2026-12-04: own public benchmark only, MySQL only, external transparent optimization first; final private three-way benchmark on Ariel unchanged, Ariel + optional runtime_once, Laravel Rust after production readiness. No public Ariel data. Existing comparison code retained for historical reproducibility but no longer run in default CI.

- New Rust ConnectionManager using mysql_async with bounded pool, mandatory session reset, lease ownership, timeout, warmup and discard. Real MySQL 8.4 CI integration tests: reuse physical ID, rollback abandoned transaction, reset variables/temp tables, prepared CRUD, commit, discard, pool contention and 800 concurrent-client sessions. Test results pending.
- IMPORTANT: pool foundation is not yet wired to the HTTP binary or PDO. No proxy listener is exposed and no DB speedup for PHP is claimed. Next: implement authenticated local MySQL protocol front end, verify actual PDO/mysqlnd prepared statements and session semantics, then benchmark public PHP fixture against its own direct DB path. Keep failure closed; no unsafe query multiplexing.
- Production gate remains open; see ROADMAP.md. Runtime remains experimental.

## Scope update and PDO baseline (2026-12-04)
- PostgreSQL support follows initial MySQL performance measurements; no PostgreSQL benchmarks needed now. Workerman was benchmarked directly, not behind Rust; optional process supervisor (start/stop/restart/status/logs/metrics) added after core, no mandatory reverse proxy. Standard PHrunner has no Workerman process.
- Added own disposable MySQL HTTP fixture and benchmark: native PDO, seeded 100 authors/10000 posts, user/search/transactional POST CRUD, exact response checks, no residual rows, same PHrunner runtime direct or optional persistent control. Future proxy uses same DSN-driven app unchanged. Default CI runs direct PDO only plus native pool tests; no other runtime comparisons.
- Added docs/MYSQL-PROTOCOL.md with transparent protocol acceptance criteria. Pool remains disconnected from PHP until authenticated protocol adapter is implemented. No proxy speedup claimed.
- Previous native pool commit 6fd6a78 was present on main but Actions did not show a run for that SHA when inspected; workflow is active. Inspect this new commit's run and fix compilation/test errors before further proxy integration.

## Build failure and corrective change
- [Run 47240431202](https://github.com/StefanoV1989/Phrunner/actions/runs/47240431202), commit 6fd6a78, failed in Rust executable linking (undefined pr_init/pr_execute/pr_free/pr_thread_init/pr_thread_shutdown/pr_shutdown). Adding a library target caused cc to attach native archive metadata to the library instead of executable. No MySQL tests or CRUD benchmark results from that run.
- Fix build.rs: explicitly link native C bridge archive and static libphp into binary only, in the same linker group, avoiding automatic cc metadata. Pool-only test targets no longer link the embedded engine. Verify with CI; do not claim fix succeeded until compiled and tested.
- User confirmed transparent SQL forwarding, no SQL rewriting or query conversion; document wire protocol and session reset requirements. Generic process supervisor accepts exact argv/cwd, Workerman foreground without -d, ordinary PHP scripts and Laravel/Ariel CLI, later stage (docs/PROCESS-SUPERVISOR.md).

## Configuration and hosting scope
- Run [47241595128](https://github.com/StefanoV1989/Phrunner/actions/runs/47241595128), commit 7fdf493, also failed with the same old C bridge linker symbols; it predates the d99c4eb linker correction. No MySQL performance data yet. Latest correction run not visible when checked; new commit includes it, do not rerun older failing SHA.
- Added per-instance TOML config (listen, threads, max_inflight, external root, public subdirectory, external ini), legacy CLI unchanged; package includes config and docs. Explicit loopback-only gate remains; standalone public/IP and virtual hosts require TLS and security work. Added regression for two independent instances, different roots/ports, private paths, invalid configs. CI pending.
- Provider mode requires OS isolation per tenant, not shared PHP process; panel reverse proxy first, direct HTTPS later. See docs/DEPLOYMENT.md. PM2-style status PID, uptime, auto/manual restart counters and exit status now explicit in docs/PROCESS-SUPERVISOR.md. No process manager implementation yet.
