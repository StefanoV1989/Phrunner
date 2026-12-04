# Benchmark protocol

First baseline: uncached PHP front-controller /ping, 4 PHP ZTS threads, 4 rounds per concurrency 1,10,25,50,100, 3 seconds each, 1 second warmup, wrk max 4 threads. Reject socket or HTTP errors. Record runner CPU, PHP build, raw samples and p50/p95/p99. This is a minimal public fixture, not an Ariel or Laravel benchmark. No response cache. The runner is reusable for another server serving the same body and handler.

Next: equivalent FPM and Workerman fixtures, same PHP version and number of execution slots; compare real Laravel application, 172/5000 route catalog, middleware, ORM and transactions; add CPU/RSS and request isolation checks. See ROADMAP.md. Do not directly compare this first minimal ping to private historical Ariel measurements.

Run: `python3 benchmarks/run.py --url http://127.0.0.1:8080/ping`.

Queue regression (run 47103531145): at c=25 the old 16-slot queue returned 25,039 non-success responses, so that measurement is invalid. Default admission now permits max(128, PHP threads*4) total buffered/executing requests, with intentional 503 only above the configured limit. Warmup and measured samples must both be error-free. No threshold is relaxed. The /slow test exercises concurrency 100 before benchmark.

## Paired public benchmark
`python3 benchmarks/compare.py` (CI installs Nginx and the Workerman dependency and builds PHP NTS first).

- Same Ubuntu runner, PHP 8.5.13, four execution slots, OPcache enabled, JIT disabled, identical PHP dispatch logic and body.
- ZTS embedded PHrunner versus normal NTS FPM/Workerman; FPM also has one Nginx HTTP worker. These are real architecture differences.
- Ping at c=1,10,25,50,100; 172/5000-route catalog and three middleware at c=25; 4 measured rounds each. The synthetic catalog is intentionally generated per request in isolated modes and once per worker in Workerman. It is an associative array, not a Radix router, and is not a framework benchmark.
- Server processes are run serially to avoid competition. Output includes raw wrk samples, median rates and latency, end-of-sample aggregate RSS (shared pages may be counted repeatedly), CPU cores consumed, and resolved Workerman dependency lock file.
- Composer resolves the 5.1-compatible Workerman release at first run; lock archived with results. Commit the verified lock for reproducibility in the next step. No private Ariel source or numbers used.
- A separate realistic Laravel comparison and DB benchmark remain planned; no claim of parity based solely on ping.

## Current scope (2026-12-04)
Historical comparisons are retained for reproducibility but removed from default CI. Only PHrunner HTTP and MySQL own benchmarks going forward. Native pool integration logs measure lease + simple prepared query + reset, not PHP HTTP CRUD. The future local MySQL proxy must pass real PDO tests before measuring application throughput. Final equivalent Ariel/Laravel Rust CRUD comparison is on a separate private repository supplied by the owner, including optional runtime_once variant. See ROADMAP.md.

### Own MySQL fixture
`applications/mysql-benchmark` is a framework-independent native PDO fixture using 100 authors and 10,000 posts, native prepared statements, deterministic user lookup and 25-row joined search, plus POST /crud (insert/update/select/delete in a committed transaction). No response caching. Each timed request validates results in PHP, the harness also validates exact output before and after every measured run. Run with a disposable DB only:

```bash
export PHRUNNER_BENCH_DSN='mysql:host=127.0.0.1;port=3306;dbname=phrunner_bench;charset=utf8mb4'
export PHRUNNER_BENCH_USER=benchmark
read -rs PHRUNNER_BENCH_PASSWORD; export PHRUNNER_BENCH_PASSWORD
python3 benchmarks/mysql.py --seed --mode direct
# optional internal control (same runtime):
python3 benchmarks/mysql.py --mode persistent
# future proxy: point the DSN at the configured proxy and use --mode proxy, no PHP modifications
```

Modes direct/persistent use normal PDO; mode proxy currently only labels and uses the supplied DSN. It does NOT start a proxy. Four 3s samples per concurrency; PHP fixture checks CRUD effects, response equivalence and zero residual writes. No competing runtime is executed. CI validation pending. See docs/MYSQL-PROTOCOL.md.

## Diagnostics checkpoint
Direct PDO failed after many fresh connections in run 47242912722; cause not confirmed. CI now runs a separately labeled persistent PDO control before direct and records safe SQLSTATE/vendor/phase and TCP state counters per sample (06=TIME_WAIT), plus MySQL connection counters. No sysctl tuning, automatic retry or relaxed error checks. Native pool benchmark extended to 8000 simple sessions plus 3200 concurrent isolation checks; not PHP HTTP RPS. See STATUS.md.

Run 47260178632 completed all persistent PDO samples; direct failed with HY000/2006 on connect. Subsequent CI uses disposable MySQL 8.4 on host-network loopback rather than Docker-published port, to isolate connection-churn/NAT behavior. Both modes use the same endpoint, no sysctl tuning or retry. Do not mix results across these environments or different runner sizes. See docs/STATUS.md.


**Verified baseline:** [47263130651](https://github.com/StefanoV1989/Phrunner/actions/runs/47263130651) completed direct and persistent PDO, all endpoints/concurrencies, zero errors under harness checks. See latest docs/STATUS.md table and raw artifact. Host network loopback removed the observed failure; exact earlier cause remains unproven. No PHP proxy benchmark yet. Next run should measure all three modes on the same machine once transparent protocol integration is verified.


Experimental third mode: CI starts the separate same-binary `phrunner mysql-proxy` process, tests real PDO with one physical connection, then runs `benchmarks/mysql.py --mode proxy --db-port 13307 --proxy-pid PID` with the unchanged fixture and four pooled connections. Combined PHP + proxy CPU/RSS measured. Direct and persistent controls still run on same runner. No SQL rewrite, no response cache; explicit protocol restrictions in docs/MYSQL-PROTOCOL.md. Results pending.


**First verified three-way result:** [47268048246](https://github.com/StefanoV1989/Phrunner/actions/runs/47268048246) succeeded. Proxy c25 user 3940.78, search 2480.26, CRUD 1120.47 RPS versus direct 4552.23/3506.07/1199.15 and persistent 10485.92/6272.03/1462.58. Proxy CPU/RSS includes both PHP and proxy process; no DB RSS/CPU. Full table in docs/STATUS.md. Next profile and optimize without weakening reset/security. No external framework comparison.


Default push CI now runs proxy-only performance benchmark (same workload and parameters), native/HTTP/PDO safety checks, and a separate sampled c25 profiling run. For a matched comparison, use Actions > Run workflow > full_comparison=true. Historical controls are not same-machine comparisons with new runs. Profile results under mysql/profile, uninstrumented throughput under mysql/proxy. Do not compare instrumented throughput to controls. Always seed directly before proxy startup.


Default iterative CI now benchmarks the native mysqlnd VIO prototype only after its actual HTTP integration tests. Same /user, /search, /crud workload, 4 PHP workers, 4 backend sockets, 1/10/25/50/100 concurrency. No external proxy process; combined resources are in the runtime process. Full comparison manual option retains all previous modes. Historical controls cannot establish a same-machine speedup.


**First verified native benchmark:** [47276692891](https://github.com/StefanoV1989/Phrunner/actions/runs/47276692891), c25 native user/search/CRUD 9357.74/5567.27/1855.13 RPS, four physical sockets, 1210429 reused sessions, clean shutdown. All 60 measured samples passed. Historical controls are from a different runner; no causal speedup claim. Full numbers and resources in docs/STATUS.md. Native opt-in restrictions remain.


Native optimization iteration: full native benchmark retains original four rounds/concurrency and workload. Separate native-profile directory: PHRUNNER_PROXY_PROFILE=1, c25, one round per endpoint, diagnostic phase/command/FFI timings and byte counters. Never combine profile RPS with throughput medians. New --rounds defaults to four. No direct/persistent benchmark on ordinary pushes.


**Verified optimized native result:** [47281676314](https://github.com/StefanoV1989/Phrunner/actions/runs/47281676314) passed all 60 samples, compatibility and independent sampled profile. Native c25 user/search/CRUD 9750.89/5922.15/1873.67 RPS, 1250927 reused sessions, four physical sockets, zero discards. Profile and resource figures in STATUS.md. Earlier runs are not same-machine controls. Next verify reset/restore behavior before optimizing, preserve mandatory reset.


Next native iteration replaces logical handshake with direct credential validation/lease acquisition; compatibility gate proves MYSQL_NATIVE_DIRECT_AUTH equals reused sessions in tests. Same benchmark and separate short profile, no repeated other controls. Legacy diagnostic mode uses PHRUNNER_NATIVE_LEGACY_HANDSHAKE=1; not measured by default. Pending CI.


**Verified direct native authentication:** [47289875875](https://github.com/StefanoV1989/Phrunner/actions/runs/47289875875), c25 user/search/CRUD 8950.93/6263.01/2187.41 RPS, all 60 samples, 1276407 direct authentications/reused sessions, four physical sockets, zero discards. Mixed throughput and increased CRUD tail latency compared with preceding separate runner. Profile shows auth 0.371 us but checkout 140.911 us; see STATUS.md. Short same-run native legacy/direct controls may isolate effects. Keep default iterative benchmark native-only.


Acquisition/reset iteration: native full benchmark with PHRUNNER_NATIVE_BATCH_RESET=1, same fixture and four workers/sockets, separate sampled profile, short native sequential reset c25 one-round diagnostic control in native-sequential-reset. No external performance comparisons repeated. Acquisition and reset counts validated; zero discards required. Default runtime remains sequential outside CI unless explicitly enabled. Pending verification.

Verified acquisition/batch reset [47291907024](https://github.com/StefanoV1989/Phrunner/actions/runs/47291907024): C25 11181.01/6558.97/1969.47 RPS, 1422267 reused sessions, zero discards, all 60 samples. Short same-run sequential control and sampled batch profile available; not equivalent instrumentation or repeated randomized A/B. See STATUS.md.

SAPI diagnostic profile: PHRUNNER_SAPI_PROFILE=1 emits one aggregate line per worker at shutdown, 1/256 requests sampled. Run python3 benchmarks/sapi_profile.py for isolated synthetic ping, route172, route5000, middleware cases (one c25 round each). Reports under benchmark-results/sapi-profile. Queue/marshal/startup/execute/shutdown/bridge_total/response measured in wall time; bridge_total includes PHP stages. No user payload logged. Native MySQL short profile also emits these lines. Do not mix profiled throughput with normal measurements. Pending CI.

**Verified SAPI profile:** [47294647248](https://github.com/StefanoV1989/Phrunner/actions/runs/47294647248) passed all gates. Native c25 11271.18/6592.04/2000.96 RPS; 1425902 reused sessions, four sockets, zero discards. Separate instrumented synthetic c25 single-round ping/route172/route5000/middleware 58376.01/45499.83/5146.23/56904.35 RPS; sampled phase details in STATUS.md and artifacts. No matched external runtime comparison, no causal improvement claim. Queue times are waiting; bridge total includes PHP stages. Optional runtime_once not enabled.

Physical transport iteration: full native benchmark with PHRUNNER_NATIVE_PHYSICAL=1 and batch reset enabled in CI, same fixture/threads, separate sampled profile, short native actor control (PHRUNNER_NATIVE_PHYSICAL=0, c25 two rounds, same batch reset). Physical lease counts checked; no external performance controls repeated. Runtime default remains actor. Pending CI; short control not randomized full matched benchmark.

**Verified physical transport:** [47303187377](https://github.com/StefanoV1989/Phrunner/actions/runs/47303187377) green, C25 physical 10735.84/6624.72/2156.48 RPS, actor short control 11128.46/6411.01/1958.18; 1418659 reused sessions, zero discards. See STATUS.md for tails and caveats.

Sizing experiment (pending CI): with the same disposable MySQL fixture seeded and native proxy environment as CI, run `python3 benchmarks/native_sweep.py`. Six thread/slot pairs, both transports, two C25 rounds per endpoint, alternating pair order; full physical benchmark unchanged. Report and raw data under benchmark-results/mysql/native-sweep; only completed pairs are reported and the aggregate is marked incomplete until all pass. No runtime defaults changed. Use the same runner and database for all pairs; CPU/RSS cover PHrunner only. This is an exploratory sweep, not a production recommendation.

Verified sizing run [47306906358](https://github.com/StefanoV1989/Phrunner/actions/runs/47306906358): 8/8 physical best, all 18 paired endpoint comparisons favor physical. Azure runner slower than prior AWS runner even for PHP-only profiles; exact cause unknown. Next sizing matrix replaces earlier six pairs with 4/4,8/8,12/12,16/16 and repeated 4/4; both transports, alternating order, two rounds, separate 60s-per-endpoint 8/8 physical soak via --duration 60 (normal default 3s). Runner diagnostics JSON before/after in benchmark-results/runner. Report slow samples without cherry-picking; no production sizing claim. Pending CI.

Verified [47309706351](https://github.com/StefanoV1989/Phrunner/actions/runs/47309706351): physical C25 16/16 9243.65/6913.96/2368.91 RPS; all scripted fault tests and 180s soak passed. Runner EPYC 9V74; hardware differs across Actions. Next sweep uses C50 (not directly comparable to C25), 12/12 to 32/32, 12/24 and 24/12, repeated 12/12, both transports, 96 samples. Separate 16/16 physical soak 120s per endpoint, and actual MySQL recovery tests in disposable CI. Pending CI.
