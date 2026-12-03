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

## Current work — paired benchmark
- Added independent public workload with ping, 172/5000 route catalog and 3 middleware, shared PHP functions.
- Same-runner PHrunner ZTS vs Nginx/FPM NTS vs Workerman NTS; PHP 8.5.13, four execution slots, same payload; Workerman prepares routes once, isolated modes rebuild. Synthetic workload, not actual framework routing.
- Measure RPS, p50/p95/p99, process-tree CPU and aggregate RSS; reject all non-success/socket errors. No response cache.
- CI validation pending for comparison. Inspect latest run and fix actual failures; record final results and resolved Workerman lock.
- Next: realistic Laravel fixture, compatibility/security P1, connection manager P2, then performance gate per ROADMAP.md. Native bootstrap optimization remains optional and deferred.
