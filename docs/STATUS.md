# Current status — 2026-12-04 (JST)

## Verified
- Run [47103531145](https://github.com/StefanoV1989/Phrunner/actions/runs/47103531145), commit 532a9fc: static PHP 8.5.13 ZTS SDK, Rust release, packaging and smoke tests succeeded. Tested OPcache, HTTP headers/cookies, JSON and form POST, 200 concurrent request isolation, denied paths, and atomic file hot edit.
- [First Linux package](https://github.com/StefanoV1989/Phrunner/actions/runs/47103531145/artifacts/15716349906) (~7.38 MB ZIP) exists. Experimental, loopback only, old queue bug.
- Minimal uncached PHP /ping, 4 threads, four runs: c=1 median 6446.415 RPS, c=10 median 23546.87 RPS. c=25 first sample 33131.45 total HTTP responses/s included 25039 non-success responses of 102711, invalid. No c=25/50/100 conclusion; not a comparison with Ariel.
- PHP SDK cache saved successfully. Avoid rebuilding PHP unless necessary.

## Current change
- Admission semaphore and configurable total in-flight limit (default max(128,threads*4)); bounded queue, permit before reading body, held until PHP job ends. Old queue was 16 for 4 workers. Preserve deliberate 503 backpressure above capacity.
- 100-client /slow regression, stricter warmup/body checks, incremental benchmark results, Cargo cache.
- New CI must establish zero errors at c=25/50/100 before marking P0 complete. Do not treat total HTTP responses as successful throughput when errors occur.

## Next
1. Read latest Actions logs and update this status with verified results.
2. Public paired benchmark with same PHP handler, PHP version/slots and runner against FPM and Workerman (no private Ariel code). Add realistic framework bootstrap workload; report raw measurements and errors, CPU/RSS.
3. Finish compatibility/security P1, then connection manager P2, per ROADMAP.md. Optional native bootstrap optimizations remain deferred.
