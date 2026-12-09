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


- [Combined native inventory and performance CI](https://github.com/StefanoV1989/Phrunner/actions/runs/47717049748), commit 4af2cdaba83acb69d491170325de1f3148f5eac4: all steps green. Paired 32-worker uncached RPS candidate/baseline ratios 1.00674 ping C25, 1.02675 ping C100, 1.01029 route C25; p95 ratios 1.01622, 0.97916, 0.99501; p99 ratios 1.13485, 0.98039, 0.99863. Initial gate passes RPS/p95; ping C25 p99 increased 13.5%, investigate/repeat before release, not proof of zero regression. New candidate shares portable INI parser/validation rules between master and satellite and adds an unprivileged stdin-only native Zend startup registry check. Full regression and paired performance CI pending. Complete configuration/extension/policy validation and activation integration remain open.


- [Native INI validation CI 47722840698](https://github.com/StefanoV1989/Phrunner/actions/runs/47722840698), commit 0323b7812949cc314efa29967ff59bb49bea9020: all steps green. Paired RPS changes -0.75%, -0.96%, -0.48%; p95 -8.91%, -3.95%, -0.20%; p99 -12.22%, -14.17%, -0.65% (ping C25/C100, route C25). Prior p99 increase did not recur; full framework/database benchmark gates still required. New opt-in isolated site portable INI pre-launch validation guard with actual runtime and protected configuration, bounded unprivileged subprocess and hot-switch rollback test. Combined CI pending. Does not yet auto-compose revisions or validate nonportable policy/extension semantics. No request-path changes.


- [Managed INI guard CI 47726316403](https://github.com/StefanoV1989/Phrunner/actions/runs/47726316403) commit e3b377c1bc07282c1e066b1da25d5f51b81ac4c7 passed all steps including hot switch and paired direct performance gate. RPS +0.90%, +0.65%, +0.27%; p95 -2.51%, -1.27%, -0.47%; p99 -4.33%, -1.18%, -0.23% (ping C25/C100, route C25). New candidate stages managed INI and worker TOML from last-good revision with explicit approval separation; static catalog and trusted inputs only, no complete semantic validation claim. CI pending. No request-path changes or stable promotion.


- [Revision staging CI 47729518565](https://github.com/StefanoV1989/Phrunner/actions/runs/47729518565), commit 8a7260a691393b5a900d4b1f96ced14548fc9684: all green. RPS +1.33%, +3.71%, +1.58%; p95 +0.56%, -1.81%, -2.02%; p99 +5.02%, +0.09%, -1.41% (ping C25/C100, route C25). Screen passed; no systematic slowdown demonstrated. Next candidate: staging from committed dynamic catalog and automatic actual built-in INI inventory, bounded isolated probe and integration tests, no HTTP-path edits. Full release comparative benchmark requirement recorded separately.


- [Live-catalog staging CI 47731939944](https://github.com/StefanoV1989/Phrunner/actions/runs/47731939944), commit 349187f1aa1b0dce5fca125037f784ff8a148581: all steps green. RPS +0.08%, +0.76%, +0.15%; p95 -1.63%, -1.23%, 0.00%; p99 -0.25%, -1.17%, -0.09% (ping C25/C100, route C25). Extend native inventory to the target's selected dependency closure, validate module identity before composition, and exercise a real extension INI lock on generated revision activation. No normal HTTP path changes; semantic validation of arbitrary nonportable values and approved activation remain open. Combined CI pending.


- Both [managed inventory CI 47736513464](https://github.com/StefanoV1989/Phrunner/actions/runs/47736513464) and [parallel extension inventory CI 47736492907](https://github.com/StefanoV1989/Phrunner/actions/runs/47736492907) green. Main candidate RPS +0.20%, -0.01%, +3.79%; p95 +5.03%, +2.31%, -2.89%; p99 +5.53%, +2.09%, -0.74%. Parallel RPS -1.78%, -1.05%, -0.83%; p95 -8.69%, +0.59%, +0.61%; p99 -23.52%, -1.23%, -0.33%. Initial screens pass, latency variability remains. Reconcile both branches' independently useful tests and CLI alias, add explicit locked-value readback before real worker readiness for opted-in managed sites. Combined CI pending; no request-handler changes or stable promotion.


- [Consolidated policy readback CI 47740463920](https://github.com/StefanoV1989/Phrunner/actions/runs/47740463920), commit 8feb7257bf27e02eda24d46b0d9f76883ce13e21: all steps green. RPS -0.86%, +1.65%, +0.88%; p95 +4.94%, -0.83%, -0.55%; p99 +3.19%, +1.20%, +0.94% (ping C25/C100, route C25). New root-only stage receipt and explicit approval command checks staged hashes and committed source/catalog snapshot, serializes cooperating publication and requests activation; tests pending. No new HTTP path processing; complete arbitrary directive semantic validation remains limited.


- [Approval CI 47743310469](https://github.com/StefanoV1989/Phrunner/actions/runs/47743310469), commit 97d18040de73b66afadd4db42cab5c5cf6a4190f: attempt 1 all functional tests green, ping C25 p95 +12.82%, p99 +27.76% failed screening; attempt 2 same commit and thresholds all green, RPS +0.86%, +0.79%, +0.12%; p95 -1.80%, -2.03%, -0.22%; p99 -10.24%, -2.73%, +0.09%. Retain failed attempt, no claim of eliminated variability. Candidate adds opt-in local checksum-pinned runtime/default package verification and automatic bound defaults, no runtime request path edits. No stable promotion; CI pending.


- [Runtime package pins CI 47746845730](https://github.com/StefanoV1989/Phrunner/actions/runs/47746845730), commit 3610c761aaee2d143d3f7d8e504dd5d612a2d8a1: all steps green. RPS +2.51%, -0.09%, +0.98%; p95 -5.50%, +7.64%, -0.35%; p99 +8.11%, +5.53%, +0.12% (ping C25/C100, route C25). No consistent throughput regression; tail variability retained for release investigation. New candidate installs checksum-pinned local runtime packages into protected content-addressed storage and requests additive catalog publication; separate site stage/approve remains mandatory. CI pending; no native HTTP path changes.


- Unified public PHP CLI candidate on top of runtime installation: one launcher in the complete and master-only packages, exec into the native or administrative implementation, public help and routing tests, local committed runtime list. Fixed regression baseline 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db reaffirmed; verify benchmark fixture equality and archive binary/source/dependency/host provenance. No request-handler modifications and no change to thresholds. Runtime install CI pending at preparation, full inherited tests included.


- Owner correction: public command is `sakerphp`, not `saker php` or `saker-master`. Renamed launcher and packaging destinations, removed namespace token, retained all subcommands and internal implementation protocols; updated collision preflight and tests. Original baseline remains 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db; no runtime hot-path changes. CI pending.


- Runtime installation CI 47755654974 and corrected CLI CI [47756566112](https://github.com/StefanoV1989/Phrunner/actions/runs/47756566112) / [47756566062](https://github.com/StefanoV1989/Phrunner/actions/runs/47756566062) green. Latest fixed-baseline RPS +0.11%, +0.04%, -0.33%; p95 +0.52%, +0.21%, +0.76%; p99 +2.47%, +0.58%, +0.31%. New TLS rotation candidate uses protected immutable cert/key generation files and existing supervisor handoff; manual issuance inputs only, ACME not yet implemented. CI pending, no HTTP-path changes.


- TLS rotation CI 47965576515 / 47965576500 failed at the public CLI test, after successful compilation of both binaries. Test script was corrupted by string replacement when inserting TLS command assertion; restore exact previously green test and add TLS assertion literally, with explicit failure diagnostics. SSL integration tests and fixed-baseline performance gate were skipped, so neither is validated yet. All prior tests retained.


- TLS rotation CI [47967643394](https://github.com/StefanoV1989/Phrunner/actions/runs/47967643394) and CLI 47967643189 green (commit 1e250de561027fca520cfe859f32c8a1d316be36). Fixed-baseline RPS +0.27%, +0.56%, +0.18%; p95 +0.21%, +0.16%, +0.57%; p99 -5.86%, -0.22%, +0.50%. New candidate adds idempotent ACME lineage reconciliation and example Certbot renewal systemd units, without request-path changes. Native issuance, public challenge routing and actual ACME integration test still open. CI pending.


- [ACME reconcile CI 47989419219](https://github.com/StefanoV1989/Phrunner/actions/runs/47989419219) and CLI 47989419230 green, commit cbb80e06b96d06d4bb812ece1ca708477456206a. Fixed baseline RPS +0.52%, -0.24%, +0.69%; p95 -11.30%, -3.94%, -1.81%; p99 -7.11%, -5.43%, -1.08%. Candidate implements isolated bounded HTTP-01 listener for protected Certbot webroots, strict exact host/token routing and dedicated service example; external public port 80 forwarding and live CA issuance still required. CI pending; normal PHP HTTP path unchanged.


- [HTTP-01 CI 48000739680](https://github.com/StefanoV1989/Phrunner/actions/runs/48000739680) and CLI 48000739698 green, commit b0e47f26e253e49022e7e18f4407b771f9b51fe5. Fixed baseline RPS +0.52%, -0.25%, +0.49%; p95 +2.72%, +0.25%, -0.35%; p99 +16.89%, +0.17%, -0.18%. Retain first workload tail outlier for investigation. Candidate adds opt-in direct public HTTP challenge/redirect listener with rootless bind capability example and non-loopback integration test; no change to normal native PHP request path. Public HTTPS handoff and HTTP application forwarding remain open. CI pending.


- [Public HTTP CI 48004712400](https://github.com/StefanoV1989/Phrunner/actions/runs/48004712400) and CLI 48004712422 green, commit 9c0ac2a4d35e0d0c40380cee681127e78c40e4b8. Fixed baseline RPS +0.87%, -0.22%, +0.90%; p95 -1.40%, +0.61%, -1.74%; p99 +7.40%, +1.92%, -1.84%. Previous C25 tail outlier smaller, not eliminated as a general risk. Public TLS handoff candidate uses explicit isolation, cgroup reserve, startup-only mode and versioned readiness; native direct default unchanged. New non-loopback integration test and previous fixed benchmark retained. CI pending; public security review still required.


- [Public HTTPS CI 48018223234](https://github.com/StefanoV1989/Phrunner/actions/runs/48018223234) and CLI 48018223024 green, commit db317b3d2cc50d82ce91e6cf09ee92a096ff3a29. Fixed baseline RPS +2.49%, +3.33%, +1.80%; p95 -1.65%, -2.17%, -1.18%; p99 +3.28%, -0.77%, -1.11%. New candidate adds opt-in public plaintext HTTP handoff with distinct readiness, original source/body, negative config and isolation tests. Single protocol per master for now; unified dual listener, ACME arbitration and public security audit pending. CI pending. No optional per-request middleware added.


- [Public HTTP handoff CI 48061679574](https://github.com/StefanoV1989/Phrunner/actions/runs/48061679574) and CLI 48061679735 green, commit 2be0d8b580a35c40a6ea8e3876b2a1973aeba7eb. Fixed baseline RPS +1.90%, +0.91%, +0.08%; p95 -2.63%, +0.01%, +0.75%; p99 +4.31%, +4.88%, +1.94%. Candidate dual public listeners under one master, disjoint per-site transport, endpoint-aware deployment/staging, existing protocol readiness and separate tables. CI pending. Same-host dual transport, redirect/ACME arbitration, actual issuance and security gate remain open.


- [Dual ingress CI 48071322580](https://github.com/StefanoV1989/Phrunner/actions/runs/48071322580) and CLI 48071322398 green, commit 7ebe232086f6d1b39f77079295bbc641ab08b2d1. Fixed baseline RPS -0.35%, +2.07%, +0.99%; p95 -10.63%, -2.82%, -1.71%; p99 -10.13%, -11.99%, -1.83%. Candidate adds disjoint TLS-site HTTP policies with ACME priority and redirect, retains HTTP application socket fast path and standalone responder. CI pending. Same-host dual application transport and initial issuance remain open. No stable promotion.


- [Unified HTTP policy CI 48081471034](https://github.com/StefanoV1989/Phrunner/actions/runs/48081471034) and CLI 48081471026 green, commit b68b41652c765ca760486a1837b11f24d1a46469. Fixed baseline RPS -0.02%, -0.42%, -0.03%; p95 -15.02%, +0.34%, +0.43%; p99 -24.40%, +0.37%, +0.58%. Candidate adds explicit external Certbot issuance orchestration for bootstrapped TLS site with plan, staging dry-run and guarded public trust reconciliation; offline tests and inherited CI pending. No live CA or stable-release claim; no PHP request-path changes.


- [Certbot orchestration CI 48166768213](https://github.com/StefanoV1989/Phrunner/actions/runs/48166768213) and CLI 48166768223 green, commit 835be271f8123fe8e090dbbdc2831e9ff1c524dc. RPS -0.47%, -0.32%, -0.28%; p95 -16.14%, -7.71%, +0.47%; p99 -17.54%, -17.82%, -0.58% vs original baseline. Offline issuance plan tested, no live CA. New same-site dual application transport candidate shares one worker/channel/generation, uses actual socket metadata, separates HTTP cache variants, tests both ports and generation replacement. CI pending; ACME on dual application sites, automatic initial TLS enablement and public CA validation open.

- Dual site transport CI 48171462119 compiled successfully and passed inherited ingress, TLS and ACME checks; the new dual test passed common PID, socket-derived scheme/port and spoofed-header assertions but failed its cache-hit assertion. Its raw request sent Connection: close, which intentionally bypasses cache under existing conservative connection-token checks. Correct fixture to omit that header in hit probes, assert Age on both protocols and retain an explicit bypass assertion. No runtime behavior or benchmark baseline changes. Benchmark was skipped in failed run; rerun pending.

- Corrected dual-site CI 48194958170 and CLI 48194958130 green at 4ff0a6ec8c39dfcb7a05ba13e5495fcc647ce85b. Fixed baseline RPS -0.90%, +0.75%, -0.44%; p95 -4.24%, -0.71%, +0.12%; p99 -10.29%, -0.96%, -0.59%. New candidate reserves HTTP-01 namespace on dual application sites per request, using shared protected token validation in isolated worker with bounded blocking I/O, distinct readiness capability and no extra handler path when disabled. CI pending. Initial TLS activation, native ACME issuance and live CA validation remain open.

- Dual-site ACME CI 48207384539 and CLI 48207384472 green at a24c80de0a57e86bc0138a2222b6ca6132a818e4. RPS -0.18%, +0.40%, +0.60%; p95 -1.13%, -0.83%, -0.63%; p99 -2.43%, -0.36%, -0.02% vs fixed original baseline. Candidate initial_tls=true permits protected dual ACME sites to start without certificate, HTTP only, with HTTPS socket descriptors rejected at the worker until a validated first TLS revision is committed. First reconcile skips old-leaf comparison only when explicitly pending; activated sites cannot deploy a certificate-free revision. CI pending. No real CA or native ACME client yet.

- Initial TLS activation CI 48209788564 failed at Rust binary compilation (E0277, two missing-option error conversions in the async serving block). Convert these to io::ErrorKind::InvalidInput; no change to successful request handling, certificate validation or benchmark baseline. Integration and performance tests were not reached. Corrected candidate CI pending.
