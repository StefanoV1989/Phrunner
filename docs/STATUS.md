# PHrunner — handoff and verified status (2026-12-04 JST)

Start here in a new chat. Public repo StefanoV1989/Phrunner, main. Read ROADMAP.md, docs/MYSQL-PROTOCOL.md, docs/DEPLOYMENT.md, docs/PROCESS-SUPERVISOR.md, README and latest Actions. Do not restart the architecture discussion. No proprietary Ariel code/data in this repository.

## Last verified run
[47242912722](https://github.com/StefanoV1989/Phrunner/actions/runs/47242912722), commit 50e98d9, job 144738974471. Build, native MySQL pool, HTTP smoke, config regression, artifact and ping passed; overall failure only at direct PDO HTTP benchmark. Previous linking issue resolved by d99c4eb; do not rerun old commits. [Binary](https://github.com/StefanoV1989/Phrunner/actions/runs/47242912722/artifacts/15792336710), [raw results](https://github.com/StefanoV1989/Phrunner/actions/runs/47242912722/artifacts/15793020200). Loopback only, experimental beta, not production-ready.

### HTTP minimal ping (PHP 8.5.13 ZTS, 4 PHP threads, OPcache, no HTTP cache)
| C | Median RPS | p50 ms | p95 ms | p99 ms |
|---:|---:|---:|---:|---:|
| 1 | 16088.43 | 0.059 | 0.098 | 0.116 |
| 10 | 56852.02 | 0.128 | 0.251 | 0.479 |
| 25 | 60247.13 | 0.379 | 0.575 | 0.888 |
| 50 | 60227.31 | 0.775 | 1.016 | 1.313 |
| 100 | 59829.18 | 1.643 | 1.954 | 2.304 |
Different GitHub runner hardware varies (latest Xeon 6975P-C, 4 logical CPUs). Not a framework/CRUD comparison. Previous run 47151194545 c25 26297.26 RPS. TOML multiple independent instances, root/public/ini, ports, hot edit, POST/cookies, OPcache, request reset tests passed.

### Native MySQL pool foundation
Real MySQL 8.4 integration tests passed: physical connection reuse, timeout, rollback abandoned transaction, cleared variable/temp table, prepared CRUD, commit, discard, pool contention. 800 sessions across 32 logical clients and four physical connections: MYSQL_POOL_OK sessions=800 physical_connections=4 elapsed_s=0.044 sessions_per_s=18104.67. Previous run 18068.45 sessions/s. This is a short Rust lease/query/return microtest, NOT PHP HTTP RPS. No proxy listener and no PDO integration yet.

### Direct PDO benchmark blocker
Fixture uses new nonpersistent PDO with native prepares per request, 100 authors and 10000 posts. /user c=1 four valid samples: 1434.41, 1431.25, 851.20, 739.11 RPS (median 1141.225, declining); c=10 first sample 1674.53 RPS, second invalid: 1386.10 total responses/s, 328 of 4177 non-success (7.85%). /search and /crud never reached. Previous run 47242192236 failed similarly (353 of 4144). Downloaded artifact server.log: 335 PDOException lines; no SQLSTATE/vendor code, so cause unproven. Likely ephemeral TCP ports/TIME_WAIT or Docker NAT connection churn, but MySQL limits or mysqlnd/ZTS issue also possible. No complete direct baseline, no pooled PHP benchmark. Never treat errors as successful throughput.

## Current commit (CI pending)
- Pool: bounded concurrent checkout admission (64 minimum, 8*max), redacted Debug/Display, mandatory session reset unchanged, explicit discard. Added saturation/cancellation regression, 8000-session native microtest and 3200-session concurrent state isolation regression. Not a comprehensive audit; no promise of absence of leaks. Pool still not wired to HTTP/PDO.
- PDO benchmark: safe diagnostic stage, SQLSTATE, vendor numeric code only; TCP state counts and ephemeral range per sample; aggregated errors and DB connection counters. Added separate persistent PDO control before direct mode, same fixture and no SQL or response cache changes. Persistent PDO is experimental control, not the recommended production mode. No sysctl tuning, no retry, no weakened thresholds. Verify latest CI and diagnose from real evidence.
- Public README: free open-source mission, AI-generated development supervised by developer with 17 years PHP experience, planned independent AI/agent review and community beta tests, stars welcome, explicit pre-production warning. No claim of production readiness.

## Immediate next steps
1. Inspect CI for pool tests, persistent and direct benchmarks. If PDO fails, read diagnostics SQLSTATE/vendor/phase and TCP counts (06=TIME_WAIT), MySQL counters. Confirm cause, don't guess. If TCP churn confirmed, document limit and choose a controlled equivalent fresh environment/cooldown or explicitly disclosed tuning for direct vs pooled comparison. Do not silently switch direct to persistent or ignore errors.
2. Review pool lifecycle, transport TLS enforcement and credential/config policy. Native pool current raw Conn access is internal only; future proxy must not expose arbitrary handles or trust client tags. Add reset/reconnect/timeout/abandoned transaction and resource soak tests. Longer benchmarks and CPU/RSS/latency measurements before claiming optimization. No security guarantee from Rust/ZTS alone.
3. Implement authenticated transparent MySQL wire protocol proxy: no SQL translation or enumeration, relay packets where feasible, one backend lease per logical authenticated session, preserve prepared statements/metadata/transactions/status, mandatory confirmed reset, discard uncertainty, no write replay. mysql_async pool is client API; raw forwarding may need separate transport/pool. Protocol and PDO integration tests before exposure. Compare direct vs persistent vs proxy on same own fixture, not other runtimes.
4. MySQL only initial performance gate, PostgreSQL support after measurement, later Redis/Memcached. Full SAPI compatibility, HTTPS/trusted forwarding, security audit/fuzz/soak, release-ready packaging and benchmark CLI. Production gate mandatory.
5. Optional native runtime_once only after external architecture complete; no mandatory PHP changes. Final private repo (owner supplies Ariel) three-way matched MySQL CRUD Eloquent vs Laravel Rust ORM: unchanged Ariel+PHrunner, optional optimized Ariel+PHrunner, Laravel Rust. Never copy private code/results into public repo.

## Historical public comparison (archived, no more external-runtime public runs)
[47152954530](https://github.com/StefanoV1989/Phrunner/actions/runs/47152954530) commit 1e2e30c, same synthetic fixture, four slots, c=25:
| Case | PHrunner RPS | FPM RPS | Workerman RPS |
|---|---:|---:|---:|
| ping | 51528.14 | 15310.69 | 188875.01 |
| route172 | 42900.22 | 15221.56 | 188110.04 |
| route5000 | 5960.54 | 4682.76 | 190731.92 |
| middleware | 52021.74 | 15026.66 | 191162.72 |
Workerman direct, no Rust reverse proxy; builds catalogs once, isolated modes rebuild. Not Ariel/Laravel. 3.37x FPM ping, 0.27x Workerman. Initial run 47103531145 fixed queue overflow in 027db3e.

## Agreed design and future work
Universal MIT (own code) runtime, static PHP ZTS, optional ABI-matched extensions via config, external app/vendor, Composer install explicit. Full request reset, hot deploy, no mandatory PHP edits. Configured per-instance root/public/ini/listen, loopback now. Standalone 80/443 TLS or panel reverse proxy eventually, virtual hosts via gateway to isolated per-tenant processes/UIDs, no same-process untrusted tenant hosting. Generic supervisor later: exact argv/cwd, Workerman foreground without -d, Laravel/Ariel queues/scheduler and PHP socket scripts, PID, statuses, uptime, restart counters, CPU/RSS, log rotation. See roadmap and docs. Never expose current beta publicly.

## Latest CI checkpoint — 2026-12-04
- [Run 47258502585](https://github.com/StefanoV1989/Phrunner/actions/runs/47258502585), commit 7e07e88, job 144791804464: build/link succeeded, unit test passed, MYSQL_ISOLATION_OK sessions=3200 clients=32 passed. Lifecycle test failed at line 77: "waiting queue did not reach bounded admission". The saturation regression used spawned tasks and short polling timeouts; this failure does not establish whether the queue limit failed or the test did not saturate it. No leak detected by the completed isolation test, not proof of universal safety. HTTP and both PDO benchmarks skipped. No new performance measurements.
- Next change replaces timing-dependent saturation with 64 explicitly polled Pending checkout futures while the sole physical lease is held, asserts the 65th fails with Overloaded, cancels the pending futures, verifies a new pending checkout is admitted, then releases the lease and checks normal SQL execution. No production admission/reset/timeout behavior is weakened. Also makes the 8000-session test tokens unique (client*250+round). CI must validate the fix; if it still fails, investigate actual pool/admission lifecycle instead of relaxing the test.
- The build also reports existing C warnings for memrchr implicit declaration and php_execute_script boolean compared with FAILURE (-1). Treat these as native safety/correctness blockers to verify against pinned PHP headers and fix; add regression before release. Do not conflate with PDO failure.
- Immediate next step: inspect new CI, then persistent/direct PDO diagnostics; transparent wire proxy still not implemented. Keep prior verified benchmarks and security gates unchanged.

## Verified results — run 47260178632 (2026-12-04 JST)
[Action](https://github.com/StefanoV1989/Phrunner/actions/runs/47260178632), commit 9ff41be, job 144797414550. Build, native pool lifecycle/admission/cancellation, isolation, HTTP/config smoke, package, ping and PDO persistent control ALL passed. Direct nonpersistent PDO failed in /user c25 round3 warmup. Proxy NOT implemented.

Native Rust: 8000 lease/query/return sessions, four physical connections, 1.211 s, 6605.72 sessions/s; concurrent_session_reset 3200 sessions/32 clients passed. Different run and test length from 800-session microtest; do not infer a performance regression from that comparison.

| Concurrency | HTTP ping RPS | Persistent PDO user RPS | search RPS | CRUD RPS |
|---:|---:|---:|---:|---:|
| 1 | 7039.13 | 1642.12 | 1307.68 | 458.74 |
| 10 | 26730.40 | 4439.15 | 3449.13 | 1172.99 |
| 25 | 30565.00 | 4359.06 | 3403.65 | 1167.47 |
| 50 | 30675.47 | 4321.88 | 3411.86 | 1174.62 |
| 100 | 30770.60 | 4274.14 | 3396.61 | 1172.64 |

Persistent PDO c25 p95/p99 ms: user 6.160/6.999, search 7.869/8.929, CRUD 22.811/25.829. PHP RSS c25 39.5/42.8/43.6 MiB. All measured samples and warmups succeeded and residual CRUD rows zero. Four established DB sockets in persistent diagnostics. This is not the Rust proxy.

Direct PDO /user c1 median 951.275, c10 median 729.315, c25 first two samples 714.15/759.68; incomplete, do not use as final comparative baseline. Failed warmup: 91 non-success of 270. 109 PDOException log entries, stage=connect state=HY000 vendor=2006 (server gone away). Host total TCP TIME_WAIT 42264; 12814 to published port 13306. Ephemeral range 32768–60999. MySQL Connections 32554, Aborted_connects 99, Max_used_connections 8, Connection_errors_max_connections 0 and other recorded Connection_errors_* zero. Strong evidence of connection churn/network path or handshake failure, not proven exact cause or exhaustion of all ephemeral ports. No evidence of exceeding server max_connections.

## Next CI change
Replace GitHub Docker service port publishing with disposable MySQL 8.4 container using Linux host network, bound strictly to 127.0.0.1:13306, X plugin disabled, authenticated readiness probe, cleanup and server logs. Same endpoint/fixture/worker settings for both PDO modes and native tests. Eliminates Docker port mapping NAT/userland proxy as a variable; no runtime behavior or security check changed, no kernel tuning, no retries, no ignored errors. Record tcp_tw_reuse and socket stats. If it fails again, examine full MySQL logs and connection churn and reproduce with a minimal standalone PHP CLI connect/disconnect test before changing runtime. Compare only within same runner/environment. Public standard Linux runner has 4 vCPU/16GB, private 2 vCPU/8GB; final private matched comparison remains required. New run pending validation.

## Latest verified GREEN checkpoint — 2026-12-04
[Run 47263130651](https://github.com/StefanoV1989/Phrunner/actions/runs/47263130651), commit 164e6e1, job 144807250394: ALL steps passed. [Linux binary](https://github.com/StefanoV1989/Phrunner/actions/runs/47263130651/artifacts/15807327888), [raw results](https://github.com/StefanoV1989/Phrunner/actions/runs/47263130651/artifacts/15808122179). Replacing Docker port publishing with host-network loopback MySQL resolved the observed failure in this run; exact former root cause not conclusively isolated. 601998 total MySQL Connections, zero Aborted_connects, Max_used_connections=8, Connection_errors_max_connections=0. Both PDO modes completed all 60 measured rounds per mode and warmups, with zero HTTP/socket errors as checked by harness; final residual CRUD row count zero. No runtime changes or kernel tuning. 

Native pool: 8000 sessions, 4 physical connections, 0.613 s, 13053.36 sessions/s; 3200 concurrent state isolation sessions passed. Saturation/cancellation regression passed. These are native Rust microtests, not PHP RPS.

| C | Ping RPS | Direct user | Direct search | Direct CRUD | Persistent user | Persistent search | Persistent CRUD |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 6501.08 | 1548.09 | 1310.32 | 540.65 | 2379.91 | 1894.55 | 627.80 |
| 10 | 23351.72 | 3977.37 | 3258.36 | 1102.83 | 6912.43 | 5170.58 | 1292.47 |
| 25 | 25896.98 | 3968.06 | 3270.48 | 1092.80 | 6938.70 | 5168.88 | 1295.30 |
| 50 | 25946.53 | 3969.28 | 3257.91 | 1084.78 | 6919.99 | 5203.73 | 1285.82 |
| 100 | 25920.85 | 3961.82 | 3254.11 | 1079.46 | 6990.43 | 5168.43 | 1304.28 |

At c25 persistent vs direct +74.9% user, +58.0% search, +18.5% CRUD. p99 ms direct/persistent: user 7.306/4.219; search 8.794/5.753; CRUD 31.026/26.976. PHP RSS 37–45 MiB, excludes DB. Same runner and workload; execution order not randomized. No Rust pool in either PHP mode. Public runner hardware varies substantially; do not compare these numbers directly to historical private benchmarks.

**Next task:** implement authenticated, loopback/Unix-socket transparent MySQL protocol session proxy, preserving raw SQL and native prepares, capability negotiation, packet sequencing, full session affinity, confirmed reset and discard on failure. Audit mysql_async limitations before choosing transport; its native pool does not expose raw packet relay. No SQL rewriting, no cross-user pools or automatic write replay. Add actual mysqlnd/PDO protocol compatibility, adversarial and concurrency tests before exposing listener, then compare same-runner direct/persistent/proxy baselines. Persistent PDO is a performance control, not a security-equivalent replacement for mandatory reset. Fix recorded C warnings and harden SAPI before production. Do not reopen resolved benchmark infrastructure unless failures recur. Keep public/private runner distinction and no private Ariel data in public repo.

## Current development — first transparent wire proxy
Implemented experimental separate `phrunner mysql-proxy` subcommand (same binary), raw MySQL packet forwarding, no SQL rewrite, loopback-only, caching_sha2_password fast authentication on warmed backend, bounded session pool, confirmed reset/restore before reuse, discard on abnormal/unsupported protocol, packet/timeout limits. See docs/MYSQL-PROTOCOL.md for explicit compatibility restrictions. Native mysql_async pool remains separately tested; raw socket pool is new code, not a wrapper around its private stream. CI adds real PDO compatibility tests with one physical connection, then same-fixture proxy benchmark with four connections if tests pass. All new proxy results PENDING. PDO direct/persistent baseline 47263130651 remains valid. No production readiness, no arbitrary SQL compatibility claim, no remote/TLS or cold backend authentication support. Next inspect CI and fix actual failures; harden protocol before exposure. No private Ariel code.

## Proxy CI checkpoint — run 47266244390
[Action](https://github.com/StefanoV1989/Phrunner/actions/runs/47266244390), commit 6a688a9, job 144817439710: build, native pool (8000 sessions/4 physical, 21278.73 sessions/s), 3200 isolation sessions, HTTP/config and both PDO baselines passed. Proxy upstream authenticated and opened/reset one physical socket, but the correct PDO frontend login was rejected with 1045 at tests/mysql_wire.php line 10. Proxy stats created=1 reused=0 reset=1 discarded=0. No valid proxy benchmark. CI erroneously continued after PHP fatal because tee masked exit status.
Same-runner c25 baseline: direct user 4677.95, search 3620.77, CRUD 1264.73 RPS; persistent 10635.03, 6254.52, 1498.95 RPS. Not comparable to different runner hardware; no proxy RPS.
Source review of PHP-8.5 ext/mysqlnd/mysqlnd_enum_n_def.h: MYSQLND_CAPABILITIES does not include CLIENT_PS_MULTI_RESULTS, but prototype REQUIRED did. This explains a deterministic mismatch for default mysqlnd; additional issues may exist. Removed optional prepared multi-results capability from both legs; retain ordinary text multi-results, fail closed on unexpected prepared multi-results. Added mysqlnd-style handshake regression including wrong proof, truncated packets and different nonce. Credential verification remains constant-time; redacted bounded rejection diagnostics. CI set -o pipefail and require MYSQL_WIRE_PDO_OK before benchmarking. New CI validation pending. Next inspect actual PDO test logs, then benchmark only after compatibility passes. No security/production claims.

## Latest verified green checkpoint — first wire proxy benchmark, 2026-12-04
[Run 47268048246](https://github.com/StefanoV1989/Phrunner/actions/runs/47268048246), commit 8f922ce, job 144823484116: ALL steps passed. [Linux binary](https://github.com/StefanoV1989/Phrunner/actions/runs/47268048246/artifacts/15809789631), [raw results](https://github.com/StefanoV1989/Phrunner/actions/runs/47268048246/artifacts/15810077763). MYSQL_WIRE_PDO_OK reuse rollback reset native-prepare binary CTE SQLSTATE savepoint auth. Wrong password correctly rejected. Compatibility test created=1 reused=2 reset=3 discarded=0. Benchmark proxy stats created=4 reused=536336 reset=536340 discarded=0. All three modes completed their samples and warmups and residual CRUD row checks. This is not proof of universal isolation or security. Native mysql_async microtest separately passed: 8000 sessions, four connections, 21236.08 sessions/s; 3200 isolation sessions passed.

| C | Direct user | Persistent user | Proxy user | Direct search | Persistent search | Proxy search | Direct CRUD | Persistent CRUD | Proxy CRUD |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1416.47 | 2700.24 | 1404.01 | 1251.73 | 1924.19 | 964.48 | 464.07 | 431.94 | 369.97 |
| 10 | 4561.56 | 10439.03 | 3903.18 | 3477.53 | 6075.50 | 2485.26 | 1189.13 | 1420.70 | 1138.97 |
| 25 | 4552.23 | 10485.92 | 3940.78 | 3506.07 | 6272.03 | 2480.26 | 1199.15 | 1462.58 | 1120.47 |
| 50 | 4553.97 | 10463.54 | 3861.66 | 3491.13 | 6240.43 | 2446.32 | 1206.47 | 1437.15 | 1150.13 |
| 100 | 4528.85 | 10598.49 | 3859.83 | 3511.15 | 6240.98 | 2448.76 | 1188.27 | 1443.35 | 1139.72 |

All values HTTP RPS. At c25 proxy vs direct -13.4% user, -29.3% search, -6.6% CRUD; proxy vs persistent -62.4%, -60.5%, -23.4%. p99 ms direct/persistent/proxy: user 6.505/3.046/8.024, search 8.226/5.011/12.152, CRUD 42.501/41.961/47.831. c25 CPU cores direct/persistent/proxy: user 1.49/1.87/2.28, search 1.35/1.50/2.11, CRUD 0.66/0.60/1.43. RSS MiB same order: user 40.0/40.0/57.6, search 44.6/43.3/60.2, CRUD 44.8/43.4/60.7. Proxy CPU/RSS includes both processes; excludes DB. Ping c25 40176.46 RPS (not comparable across different runner machines).

**Next task: profile and optimize wire proxy, not SQL or isolation semantics.** Existing implementation allocates a Vec and reads/writes every response packet individually, incurs additional frontend TCP/auth round trips, and performs three acknowledged commands on recycle (COM_RESET_CONNECTION, COM_INIT_DB, SET NAMES). These are hypotheses, not measured bottleneck attribution. Measure per-phase and per-command timing, packet counts and bytes, separate benchmark/profiling runs. Evaluate bounded reusable buffers, batched packet forwarding preserving sequence and response framing, Unix-domain frontend transport, and removal of redundant restoration round trips ONLY if server/session behavior is verified and isolation tests expanded (schema, charset, session variables, temp tables, transactions, prepared IDs, errors, connection failures). No dropping mandatory reset, no SQL rewriting, no silent retries, no persistent PDO replacement masquerading as proxy. Preserve same-workload benchmark, measure CPU and latency, repeat with varied order. Next aim to beat direct and approach persistent on comparable resources. Maintain cold-auth/TLS/protocol/security/compatibility release blockers, native C warning follow-up, idle socket handling and resource caps. No production deployment. No private Ariel data. Public/private runner difference remains important.

## Current optimization iteration — profile first
User approved proxy-only iterative benchmarks, retaining the same HTTP fixture, four PHP threads, four physical upstream connections, concurrency 1/10/25/50/100, four rounds and strict zero-error checks. CI default skips the HTTP ping and direct/persistent performance controls (still smoke tests + native pool tests + actual PDO compatibility gate); manual workflow_dispatch full_comparison=true restores all three on same runner. Always seed disposable DB directly and warm upstream auth before proxy startup. Historical numbers are a reference, not a controlled cross-run speed comparison. Separate sampled profile at c25 after the uninstrumented proxy benchmark. Measure auth, checkout, auth reply, whole session, command-level relay round-trip (hex command code), reset, schema restore and charset restore. One session in 256 sampled, aggregate timings only, no SQL/credentials/payload logs. Profile is diagnostic, not throughput data. Results pending.
Mandatory reset on logical PDO session return (NOT per query) remains unchanged. Physical sockets already persistent. Transaction state alone cannot prove clean session; user variables, temporary tables, locks, autocommit, SQL mode, charset/schema, time zone, prepared statements survive independently. Added real PDO regression for nontransactional state mutations and defaults after reuse. Distinct CI frontend and upstream passwords; PHP benchmark child strips proxy configuration/credentials. Same-UID isolation is not a production security boundary. No automatic PDO persistence override. Future optional native mysqlnd/PDO transport experiment could avoid frontend handshake/network with per-request lease/reset and full API compatibility; not implemented, not default until proven. Next inspect profile, then reusable packet buffers and batched IO, Unix socket, verified restoration optimization. Do not drop reset or infer clean state from SQL text or transaction flags. Keep user/application security context separate. All new results pending.
