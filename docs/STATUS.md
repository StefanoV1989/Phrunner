# Current verified status

- [v0.3 CI 47487105802](https://github.com/StefanoV1989/Phrunner/actions/runs/47487105802), runtime commit fd32fc085ab57f391f1bf97ad3d71b0acfccae58: classic hot deploy, host allowlist, 4,240 concurrent lifecycle checks, TLS, classic SAPI/streaming, inline persistent callback, direct PostgreSQL PDO/pgsql, native PostgreSQL pool, MySQL native transport all passed.
- [Corrected full Laravel saturation sweep 47542384518](https://github.com/StefanoV1989/Phrunner/actions/runs/47542384518): 8/16/32 workers, C25/C50/C100, all 648 measurements and summary passed. Exact v0.3 runtime, four shared logical CPUs per job. FPM keepalive tail-latency spikes remain visible; classic FrankenPHP only, not its worker mode. README reports matched 32-worker results; the prior partial run is historical.
- [v0.4 CI 47543018616](https://github.com/StefanoV1989/Phrunner/actions/runs/47543018616), runtime commit 6e14ad76e3d905e6cf07e4ca65d8f84512c143b5: all runtime gates passed, including native isolated virtual-host routing, upstream failure handling, last-good atomic route reload, TLS, direct PostgreSQL, native PostgreSQL pool and PgBouncer PDO/pgsql session-pooling integration.
- [CI #47](https://github.com/StefanoV1989/Phrunner/actions/runs/47547083774), commit b8bafeb: edge aggregate buffer reservation and slow-reader admission/disconnect tests passed.
- [CI #50](https://github.com/StefanoV1989/Phrunner/actions/runs/47597272732), commit 8578348: native libpq pool passed exclusive reuse, rollback, DISCARD ALL, prepared/temp/lock/LISTEN cleanup, SCRAM rejection, saturation, backend termination recovery and drain; 336 matched database samples passed. Test stats created=2 reused=209 reset=211 discarded=1 saturated=1 drained=true (intentional faults). See README for matched measurements.
- [PR #1](https://github.com/StefanoV1989/Phrunner/pull/1) merged experimental pool and edge hardening into release/v0.4-candidate at f4ddc87; [CI #52](https://github.com/StefanoV1989/Phrunner/actions/runs/47604236653) passed combined validation (all linux-x86_64 steps successful; publish skipped).
- v0.4 CI publication step was skipped. Keep runtime artifact/checksum tied to the tested commit; these documentation updates do not constitute a new binary build.

## Remaining release gates

- PostgreSQL: experimental libpq pooling now verified independently; one explicit password-authenticated UTF8 loopback profile per process. Multi-alias registry, remote verified TLS, credential rotation, persistent handle/cancellation safety, nonmatching/direct policy and broader compatibility remain release review items. PgBouncer and stock direct connections remain options.
- Virtual hosts: separate worker services managed by systemd; no integrated supervisor, public ingress, streaming through the buffered edge, WebSocket or automatic certificate provisioning.
- Security: final audit is not complete. The edge owned-buffer admission fix passed #47; process-wide RSS, HTTP/TLS/kernel buffer overhead, slow-header/connection limits and timeout behavior require further stress/audit before promotion. Also review header and framing behavior, proxy trust, tenant OS isolation, TLS, native PHP/C boundaries, database cleanup and persistent application state.
- Continue using trusted loopback deployments only. No production-ready or security certification claim. Do not promote a stable release solely on green CI.

Documentation-only checkpoint: [full matched database benchmark](DATABASE-BENCHMARK.md) (all 42 median rows, classic PHP/no PDO persistence/no response cache), and [hot deployment contract](HOT-DEPLOY.md) distinguish verified classic source edits, verified marker-driven persistent worker recycling and planned release-generation orchestration. No cache implementation or runtime changes. Combined CI #52 subsequently passed; the exact binary is f4ddc87.

- [CI #52](https://github.com/StefanoV1989/Phrunner/actions/runs/47604236653) confirms integrated classic hot deploy, edge slow-reader budget, native PostgreSQL PDO/pgsql and all 336 matched DB samples. At 16/C50 pooled MySQL user/search/CRUD 13082.10/8231.88/3359.35 RPS and pooled PG 16741.77/8731.49/6225.73 RPS. Separate runner from #50; do not interpret differences as causal regressions. Direct origin benchmark, not managed edge throughput. [Audit CI #53](https://github.com/StefanoV1989/Phrunner/actions/runs/47605981046) completed successfully, including HTTP regression and all benchmark steps; publish skipped. No stable release promoted.
- Owner-approved design additions: [multi-PHP packaging and direct-path performance gate](MULTI-PHP.md), [hosting/ACME/panel control plane](HOSTING-CONTROL-PLANE.md), [cache and event-driven deployment](NEXT-RUNTIME-DESIGN.md), [approved future brand](../branding/README.md). Design only; implementation/validation pending.

Owner confirmed hybrid packaging: default native embedded PHP with optional installed versioned runtimes; no forced internal proxy for direct single-site. See MULTI-PHP.md. Audit branch CI #53 is green; audit is not complete and stable release remains unpromoted.

## 2026-12-06 continuation

- [PR #2](https://github.com/StefanoV1989/Phrunner/pull/2) merged the direct buffered-response admission fix verified by CI #53, into candidate commit 341652ad80a3d5468c23c58142d3d9e22876de71. [Combined CI #55](https://github.com/StefanoV1989/Phrunner/actions/runs/47612311050) running. See CORE-AUDIT.md for open audit findings; no stable promotion.
- [Native edge overhead workflow](https://github.com/StefanoV1989/Phrunner/actions/runs/47612431227) launched on ci/edge-overhead commit 22316280d4e249ccac674bcf176f180e84c83125: 224 planned samples, same PHP 8.5.13 and binary, pooled MySQL/PostgreSQL, classic uncached ping/user/search/CRUD, workers 4/16/32, C1/25/50 for 4 workers and C25/50 for 16/32, two alternating passes, 5s measurement/1s warmup. Edge vs direct includes total server CPU/RSS; loopback plaintext only, one active site, no future supervisor or different-version performance claim. Configure equal 128 admission slots (edge 3072 MiB logical reservation, not allocated memory). Results pending. Do not publish overhead percentages before completion. Source: https://github.com/StefanoV1989/Phrunner/blob/ci/edge-overhead/benchmarks/edge_overhead.py
- Managed multi-site uses isolated complete SakerPHP instances even for the bundled PHP version (reuse the same executable, no download needed), native edge reverse proxy on public ports only after public ingress audit, local backends; same PHP version does not justify sharing untrusted application state. Single-site mode preserves direct in-process path. Evaluate optional trusted primary direct path separately, not enabled by default or at the expense of isolation.


## 2026-12-07 hosting continuation

- [Extension dependency regression](https://github.com/StefanoV1989/Phrunner/actions/runs/47705539552), commit `42b2fc6a148f2d2c0e47f7f53afe6cc7ffb76324`, completed successfully on 2026-12-06 at 21:52 UTC. PHP-free master, hosting/cgroup/recovery, TLS handoff, PHP 8.4.28/8.5.13 hot switch, live extension catalog, protected import and native ZTS dependency integration all passed. No publication or stable promotion.
- Next candidate: checksum-pinned local extension packages (see EXTENSIONS.md), reusing the existing publication/probe pipeline. CI pending. Signed remote distribution and broader package lifecycle still open. Next planned phase: PHP INI override-only migration, then ACME/TLS, process manager/cron, management CLI/API, monitoring/migration, installer, full audit/stress/benchmarks and 1.0 release gate. SakerPanel follows core stability.


- [Local extension package CI #37](https://github.com/StefanoV1989/Phrunner/actions/runs/47709543100), commit `2907a880765cd25b7c718021ec70f7ac166f8bc6`: full hosting and real native package/dependency regression passed. No stable promotion.
- Next branch: offline PHP INI migration planner (see PHP-CONFIG-MIGRATION.md). Strict portable subset, full-template versus explicit override semantics, private candidate and redacted report. Exact embedded PHP 8.4/8.5 integration CI pending; automatic inventory/default discovery, admin policy and deployment integration remain subsequent work.


- [PHP INI migration CI](https://github.com/StefanoV1989/Phrunner/actions/runs/47713247852), runtime commit `4f446dc7006d7b8d6c10e1817e3bbeecc186c3db`: workflow completed successfully. Offline planner scope remains unchanged; automatic default/inventory discovery, semantic validation and activation integration still pending. Owner approved the complete HTTP parity queue including load balancing and HTTP/3, explicitly excluded FastCGI proxy and WAF. Documentation-only checkpoint; no new runtime changes or stable promotion.


- Next candidate: native unprivileged INI inventory and portable compiled startup defaults for PHP 8.4/8.5. No HTTP request-path changes. New paired direct PHP benchmark screen against verified 4f446dc on the same runner (alternating order, 32 workers, uncached ping C25/C100 and route C25). Results pending. This is an initial screening gate, not a full Laravel/DB benchmark or proof of zero overhead.


- Public command naming follow-up: package aliases `saker` and `saker-master` point directly to the existing binaries. No server code or request path change. Packaging/alias CI pending; earlier native inventory and direct performance run 47715142391 remains independent. No full rebrand or release promotion.


- CLI alias package smoke test 47715354545 passed. Native inventory/performance run 47715142391 was still in progress at this checkpoint; no promotion or performance claim. Independent first-install CLI collision preflight candidate added (read-only, no request-path changes), pending its focused CI. Full installer ownership/atomic publication remains future work.


- CLI conflict preflight [47715688823](https://github.com/StefanoV1989/Phrunner/actions/runs/47715688823) passed; prior alias CI also green. Native inventory/performance [47715142391](https://github.com/StefanoV1989/Phrunner/actions/runs/47715142391) still running at check, no observed errors; HTTP gateway/TLS regression steps passed. Independently advance offline INI capture, repeat upgrades, admin policy conflict reporting and atomic no-clobber candidate publication on a separate branch; focused PHP-free CI pending. No runtime or HTTP path changes and no stable promotion.


- Offline override/policy CI [47716044866](https://github.com/StefanoV1989/Phrunner/actions/runs/47716044866) passed. Native inventory CI [47715142391](https://github.com/StefanoV1989/Phrunner/actions/runs/47715142391) passed all previous hosting, TLS, extension and migration regression steps but failed the new inventory test: its unconditional opcache.enable expectation did not match the empty-INI 8.4 runtime. Benchmark was skipped, not failed or passed. Correct test to compare with the actual same-build embedded SAPI using an empty config, retain required core directives and reject invented startup keys. Combined CI now includes the verified offline override tests and original paired performance gate. No runtime/request code modification in this checkpoint; no release promotion.
