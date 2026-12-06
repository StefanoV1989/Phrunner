# Matched database benchmark: MySQL vs PostgreSQL (classic PHP)

## Verified run and reproducibility

[CI #50 / linux-x86_64 job](https://github.com/StefanoV1989/Phrunner/actions/runs/47597272732/job/145917096281), runtime source [8578348d6cc9bcdb1933005e11b1c32abf495767](https://github.com/StefanoV1989/Phrunner/tree/8578348d6cc9bcdb1933005e11b1c32abf495767), completed 2026-12-06 UTC. The binary predates the combined v0.4 edge merge. Hosted Linux x86_64 runner, 4 available logical CPUs (AMD EPYC 9V45), PHP 8.5.13 ZTS, MySQL 8.4 and PostgreSQL 17 container tags, loopback, same host for runtime, database and load generator. CPU contention and floating container tags limit reproducibility across machines/dates. No claim about a 32-physical-core machine.

- **Classic PHP lifecycle in every measured arm.** PHP application request startup/shutdown per HTTP request; no persistent application callback, no `phrunner_run_once`, no persistent PDO connection or pg_pconnect, no HTTP response cache. OPcache enabled with supplied timestamp-revalidation configuration; JIT disabled in supplied php.ini. Rust server and native pools remain resident independently of the PHP lifecycle. Requests use direct loopback server port, not the virtual-host edge.
- Four arms: direct stock PDO MySQL, native PHrunner MySQL physical pool, direct stock PDO PostgreSQL/libpq, native PHrunner exclusive libpq pool. PostgreSQL pool uses original libpq with a Rust lease registry and explicit exact profile; no PgBouncer in measured pool arm. Physical pool budget equals PHP worker count; direct arms do not use a pool. Native PDO prepared statements throughout.
- Same PHP fixture: [connection.php](../applications/mysql-benchmark/connection.php), [seed.php](../applications/mysql-benchmark/seed.php), [public/index.php](../applications/mysql-benchmark/public/index.php). 100 authors, 10,000 posts, primary keys and author index. User: parameterized author ID 42. Search: join authors/posts, ordered by post ID, 25 records. CRUD: POST starts transaction, insert, retrieve generated ID, update, select, delete, commit; validates values and affected rows. PostgreSQL uses INSERT RETURNING; MySQL uses lastInsertId. No writes cached or skipped. DB defaults, storage engines, authentication, generated-ID and protocol details are not identical; do not generalize the comparison to all applications or claim equal durability settings.
- [Driver](../benchmarks/db_matched.py), [HTTP harness](../benchmarks/mysql.py), [load generator](../benchmarks/run.py). 4, 8, 16, 32 PHP workers, C1/10/25/50/100 for 4 workers, C25/50/100 otherwise; 4 arms, 3 endpoints, 2 opposite-order passes = 336 samples. Each sample uses 1-second warmup, 3-second measurement, wrk with up to 4 load-generator threads. A fresh PHrunner process per arm/pass/worker setting, not per individual request. Values are medians of two measured passes, not theoretical maxima.
- Exact HTTP status/body validated before and after each measured sample; socket and HTTP error guards, final empty CRUD table assertion, native pool reuse/drain counters, zero unexpected discarded/saturated leases in PostgreSQL measured arms. The independent intentional-fault regression reported created=2, reused=209, reset=211, discarded=1, saturated=1, drained=true. This is not a benchmark aggregate. All 336 samples passed.
- Run artifact `benchmark-results`, subdirectory `db-matched/`: samples.json, report.md, run.log, w*/pass*/engine-mode/ raw wrk output, per-endpoint p50/p95/p99, CPU/RSS and TCP diagnostics. CPU/RSS measure PHrunner process tree, not database server; RSS is not peak heap. Logs and artifacts belong to exact CI revision. These are uncached PHP database microbenchmarks, not Laravel results. Separate [Laravel benchmark in README](../README.md) uses a different workload.

## Full measured throughput table

RPS medians; C = concurrent HTTP connections. Ratios are reproduced verbatim from the run report.

| Workers | C | Endpoint | MySQL direct RPS | MySQL pool RPS | PG direct RPS | PG pool RPS | MySQL pool/direct | PG pool/direct | PG/MySQL pool |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 4 | 1 | user | 2493.22 | 4169.05 | 202.10 | 4239.19 | 1.672x | 20.976x | 1.017x |
| 4 | 1 | search | 2080.24 | 3139.45 | 190.19 | 2830.80 | 1.509x | 14.884x | 0.902x |
| 4 | 1 | crud | 834.26 | 910.98 | 170.26 | 1293.35 | 1.092x | 7.596x | 1.420x |
| 4 | 10 | user | 6648.92 | 10378.40 | 363.86 | 13961.56 | 1.561x | 38.371x | 1.345x |
| 4 | 10 | search | 5368.82 | 7434.99 | 350.26 | 8757.10 | 1.385x | 25.001x | 1.178x |
| 4 | 10 | crud | 1709.05 | 2463.07 | 331.90 | 4841.23 | 1.441x | 14.586x | 1.966x |
| 4 | 25 | user | 6586.73 | 10337.08 | 359.63 | 13984.61 | 1.569x | 38.886x | 1.353x |
| 4 | 25 | search | 5316.24 | 7380.09 | 349.49 | 8701.65 | 1.388x | 24.898x | 1.179x |
| 4 | 25 | crud | 1957.59 | 2483.79 | 331.67 | 4944.15 | 1.269x | 14.907x | 1.991x |
| 4 | 50 | user | 6606.70 | 10295.11 | 365.56 | 14012.53 | 1.558x | 38.332x | 1.361x |
| 4 | 50 | search | 5284.00 | 7427.99 | 347.79 | 8631.75 | 1.406x | 24.819x | 1.162x |
| 4 | 50 | crud | 1765.87 | 2170.87 | 329.12 | 4864.78 | 1.229x | 14.781x | 2.241x |
| 4 | 100 | user | 6638.14 | 10115.83 | 367.38 | 13975.38 | 1.524x | 38.041x | 1.382x |
| 4 | 100 | search | 5316.59 | 7281.59 | 347.78 | 8635.03 | 1.370x | 24.829x | 1.186x |
| 4 | 100 | crud | 1543.05 | 2494.39 | 329.95 | 4847.49 | 1.617x | 14.692x | 1.943x |
| 8 | 25 | user | 8094.02 | 12613.09 | 398.31 | 16888.59 | 1.558x | 42.401x | 1.339x |
| 8 | 25 | search | 6561.59 | 8794.56 | 381.04 | 10042.15 | 1.340x | 26.355x | 1.142x |
| 8 | 25 | crud | 2150.30 | 2344.52 | 367.59 | 5893.88 | 1.090x | 16.034x | 2.514x |
| 8 | 50 | user | 8227.78 | 12304.11 | 397.17 | 16928.51 | 1.495x | 42.623x | 1.376x |
| 8 | 50 | search | 6508.73 | 8825.05 | 379.24 | 10069.03 | 1.356x | 26.551x | 1.141x |
| 8 | 50 | crud | 2167.37 | 2371.80 | 365.42 | 5886.00 | 1.094x | 16.108x | 2.482x |
| 8 | 100 | user | 8109.88 | 12141.78 | 401.24 | 16945.78 | 1.497x | 42.234x | 1.396x |
| 8 | 100 | search | 6487.64 | 8927.81 | 379.13 | 10049.26 | 1.376x | 26.506x | 1.126x |
| 8 | 100 | crud | 2127.85 | 2375.05 | 361.60 | 5763.01 | 1.116x | 15.938x | 2.426x |
| 16 | 25 | user | 8774.35 | 13817.31 | 394.54 | 17543.32 | 1.575x | 44.465x | 1.270x |
| 16 | 25 | search | 6748.60 | 9759.51 | 370.19 | 10123.92 | 1.446x | 27.348x | 1.037x |
| 16 | 25 | crud | 2599.41 | 2940.61 | 363.55 | 5950.82 | 1.131x | 16.369x | 2.024x |
| 16 | 50 | user | 8933.69 | 13824.29 | 392.71 | 17915.22 | 1.547x | 45.619x | 1.296x |
| 16 | 50 | search | 6732.84 | 9787.43 | 366.62 | 9995.59 | 1.454x | 27.264x | 1.021x |
| 16 | 50 | crud | 2776.78 | 2973.97 | 368.33 | 6004.17 | 1.071x | 16.301x | 2.019x |
| 16 | 100 | user | 8836.14 | 13564.88 | 389.77 | 17910.86 | 1.535x | 45.952x | 1.320x |
| 16 | 100 | search | 6801.56 | 9746.51 | 370.05 | 9988.85 | 1.433x | 26.993x | 1.025x |
| 16 | 100 | crud | 2654.99 | 2941.18 | 367.42 | 5875.96 | 1.108x | 15.992x | 1.998x |
| 32 | 25 | user | 8397.55 | 14278.17 | 391.22 | 17333.92 | 1.700x | 44.307x | 1.214x |
| 32 | 25 | search | 6188.66 | 10058.02 | 372.58 | 9384.61 | 1.625x | 25.188x | 0.933x |
| 32 | 25 | crud | 3367.47 | 4008.85 | 358.44 | 5504.18 | 1.190x | 15.356x | 1.373x |
| 32 | 50 | user | 7525.39 | 14293.92 | 387.74 | 17654.89 | 1.899x | 45.533x | 1.235x |
| 32 | 50 | search | 5769.60 | 9773.79 | 360.05 | 9467.76 | 1.694x | 26.296x | 0.969x |
| 32 | 50 | crud | 3565.49 | 4124.57 | 350.51 | 5677.49 | 1.157x | 16.198x | 1.377x |
| 32 | 100 | user | 7675.45 | 13707.51 | 387.63 | 17650.74 | 1.786x | 45.534x | 1.288x |
| 32 | 100 | search | 5760.28 | 9655.31 | 364.71 | 9334.67 | 1.676x | 25.595x | 0.967x |
| 32 | 100 | crud | 3564.41 | 4099.98 | 355.00 | 5751.01 | 1.150x | 16.200x | 1.403x |

## Interpretation

At 16 workers and C50, PostgreSQL pooled user/search/CRUD reached 17,915.22 / 9,995.59 / 6,004.17 RPS; the native MySQL pool reached 13,824.29 / 9,787.43 / 2,973.97. At 32 workers and C25, MySQL search exceeded PostgreSQL (10,058.02 vs 9,384.61). Best PostgreSQL search is 10,123.92 at 16/C25. Direct PostgreSQL's low baseline includes per-request connection creation and SCRAM authentication; the 45.619x user gain is pool vs direct at matched 16/C50, not a claim that PostgreSQL is 45x faster than MySQL or that every application benefits equally. A future benchmark should also include stock PDO persistent/PgBouncer controls, longer runs and end-to-end DB CPU/durability measurement. No production-readiness claim.

## Deployment

Classic mode can replace application PHP files without rebuilding the Rust executable or restarting the process, with timestamp revalidation and an atomic deployment procedure. Persistent callback mode is optional and has different reload/cleanup requirements. See [hot deployment contract](HOT-DEPLOY.md). No HTTP response cache is implemented or included in these results.
