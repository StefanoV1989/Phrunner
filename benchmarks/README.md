# Benchmark protocol

First baseline: uncached PHP front-controller /ping, 4 PHP ZTS threads, 4 rounds per concurrency 1,10,25,50,100, 3 seconds each, 1 second warmup, wrk max 4 threads. Reject socket or HTTP errors. Record runner CPU, PHP build, raw samples and p50/p95/p99. This is a minimal public fixture, not an Ariel or Laravel benchmark. No response cache. The runner is reusable for another server serving the same body and handler.

Next: equivalent FPM and Workerman fixtures, same PHP version and number of execution slots; compare real Laravel application, 172/5000 route catalog, middleware, ORM and transactions; add CPU/RSS and request isolation checks. See ROADMAP.md. Do not directly compare this first minimal ping to private historical Ariel measurements.

Run: `python3 benchmarks/run.py --url http://127.0.0.1:8080/ping`.
