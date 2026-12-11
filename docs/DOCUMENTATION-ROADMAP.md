# Documentation gate — mandatory for every feature

The canonical current implementation manual is [docs/manual/README.md](manual/README.md). Owner decision: maintain it during development, never postpone parameter documentation until release. The historical checklist below remains for coverage.

Every roadmap implementation commit/PR must:
1. Update the matching current manual section and index if needed in the same change.
2. Document every added, changed, deprecated or removed TOML key, SakerFile directive/flag, CLI argument, PHP API, environment variable, limit, default, allowed value, scope and conflicts; include required permissions, dependencies, precedence and reload/restart impact.
3. Include a realistic minimal example and, where useful, complete configuration, expected behavior, failure handling, migration/rollback, security limits and troubleshooting.
4. Link exact source and applicable CI/tests; distinguish planned, implemented candidate and verified. Never describe proposal syntax as supported. Use English-first Markdown consistent with repository; translated manuals may follow.
5. Add or update automated example/contract tests (parse/compile SakerFile and TOML, check CLI routing and actual behavior where feasible). Ensure doc examples use current names; no unsupported placeholder feature. Keep a manual/schema coverage checklist. Before stable release add CI verification of example and reference coverage; track omissions explicitly, don't claim completeness without review.

A feature is not "done" until implementation, relevant functional/security regression tests and corresponding documentation are present; tests may execute together at a batch checkpoint, with each feature remaining an unverified candidate in the meantime. The full paired performance gate is mandatory at macroarea closure rather than every feature; see ROADMAP.md CI cadence. Update roadmap/status with manual path and verification. New release packaging must ship matching docs. Documentation-only changes may skip expensive native CI if they do not change executable examples/tests; the example validation status must be explicit.

## Historical requirements and coverage checklist

# Documentation release requirements
Publish versioned, English-first documentation (README quick start, reference and guides), with a clear supported/experimental/planned distinction. Future dedicated docs site optional; source Markdown in repository is canonical. Keep commands/config examples runnable on supported Linux releases, test examples in CI, show exact version and prerequisites, troubleshooting and migration/rollback. Each feature PR updates docs and tests together. No marketing speed claims beyond verified matched benchmarks.

Required sections before production:
- Installation, package checksum and system libraries, upgrade/rollback, systemd, local quick start and Composer deployment.
- Architecture and lifecycle: Rust HTTP, Zend ZTS, request/worker boundaries, OPcache, extension compatibility, native DB transport and limits, no blanket leak-free promise.
- CLI reference: every command/flag, arguments, defaults, exit statuses and examples; configuration validation and reload.
- Configuration reference: every TOML key, type, default, valid range, scope, required/optional, conflicts, examples, secret handling, restart/reload impact. Global and per-site settings.
- Three modes: standalone PHP/static, hosting multi-domain isolated users, reverse proxy (including non-PHP). TLS/ACME, IP/ports, DNS, vhosts, trusted forwarded headers, Unix sockets, permissions, resource limits.
- PHrunnerFile language: formal grammar, all supported directives/conditions/flags/captures/variables, matching and query semantics, ordering, examples, automatic per-app discovery, tenant ownership vs admin policy, hot reload, invalid configurations, first-load default front controller fallback, last-valid rules on failed updates, PHrunnerFile.errors.log append/rotation/troubleshooting, security limits of fallback, migration from Apache/Nginx/Caddy. Current draft REWRITE-SPEC.md is not working syntax yet.
- Database configuration: PDO unchanged, supported MySQL versions/options, pool sizing, reset/auth/credentials/TLS, PostgreSQL when verified, troubleshooting and safe fallback policy.
- Hot deployment/reload, atomic releases and OPcache, process manager, logs/metrics, failure handling, load and security tests.
- Benchmark reproduction, environment, lifecycle comparisons and limitations; no private Ariel data.
- Security guide, threat model, known limitations, reporting, release gates and compatibility matrix. Never tell users to expose experimental builds.

- Optional Docker guide: tested versioned images, local Compose quick start, bind mounts and hot reload, public root, matching PHP CLI/Composer and extensions, non-root permissions, secret injection, real service DNS vs virtual database aliases, health/readiness, network exposure, resource caps, image digests/architecture and upgrade/rollback. Native install remains first-class. See DOCKER-ROADMAP.md.

- Static-only deployment reference: no PHP init, index handling, MIME/security allowlist, SPA opt-in, method/404/HEAD/range/cache policy, bounded file transfer, browser WASM as static asset, no server-side Rust or automatic WASM execution; tested examples and benchmark limitations. See STATIC-SITES.md.

- Unified web dispatch examples: mixed static frontend + public/api/index.php and private PHP application code; pure static without php.ini/index.php, normal direct URLs and rewrite-selected nested entrypoint, actual CGI metadata, no static-mode switch. Distinguish per-request PHP bypass from once-per-process Zend initialization; document tested entrypoint/OS policy and defaults.

- Standard installed multi-site server guide (no mandatory hosting flag), arbitrary approved roots, systemd/virtual hosts, per-site optional PHP and DB, Authorization default/opt-out, panel migration limitations, graceful config and source reload, direct vs multi-site matched benchmarks. See SERVER-INSTALLATION.md.

- Public framework-neutral compatibility matrix and tested deployment examples: Laravel, Symfony, CakePHP, WordPress, plain PHP, pinned versions and prerequisites, conventional Composer/entrypoint/rewrite configuration, reproducible matched public workloads and raw metrics. No proprietary Ariel integration, no PHanel dependency; neither is scheduled. Document implementation and AI-assisted development honestly.

## CI cadence: functional checkpoints and macroarea performance gates (owner requirement)

Historical policy superseded by the current CI cadence below; full native regression and paired benchmark are reserved for macroarea closure.

## Batched development and CI cadence (owner requirement, supersedes per-feature execution)

## Current CI cadence — owner requirement, 2026-12-11

Starting with Load Balancing (the next macroarea after Reverse Proxy), develop the whole macroarea before launching the expensive native regression. No routine intermediate full functional checkpoints. At most one optional lightweight midpoint check (public CLI, or a narrowly scoped check of the affected component when needed); skip it if unnecessary. Ordinary development pushes may retain their automatic lightweight public CLI workflow, but must not request native full regressions. Use neither `[checkpoint]` nor `[benchmark]` during routine intermediate development; `[master-test]` only for a deliberately selected focused master check, not as a recurring gate. Keep all relevant implementation tests and documentation in each development batch, run feasible local/focused checks, and label unverified candidates honestly.

At macroarea completion, use `[benchmark]` exactly once for the final candidate: full functional/security/compatibility regression plus original fixed paired native benchmark against `4f446dc7006d7b8d6c10e1817e3bbeecc186c3db`. If the closing gate fails, fix and rerun it on the corrected candidate; never waive checks or weaken thresholds. Do not reset baseline or compound tolerance. A full interim regression is exceptional and requires explicit owner approval, not an automatic reaction to every feature. The current Reverse Proxy checkpoint already launched is not cancelled; finish its residual work and proceed directly to its closing gate, with corrections as needed.

After the closing gate passes, perform the separate mandatory consolidated manual/configuration/CLI review and document exact source, CI and benchmark artifact in ROADMAP/STATUS. Do not start the next macroarea before documentation sign-off. Workflow triggers are unchanged: `[checkpoint]` still means full functional regression without benchmark, not a lightweight check. `[benchmark]` still means full closing gate. Documentation-only policy changes use `[skip ci]`. This instruction supersedes all earlier routine half-macroarea functional checkpoint policies.


## Mandatory post-benchmark documentation sign-off (owner requirement)

At the end of EVERY macroarea, after the exact final candidate passes the functional/security/compatibility checkpoint AND the full fixed-baseline benchmark, perform a distinct documentation closure step before beginning the next macroarea. Consolidate the incrementally maintained manual into a current user-facing guide, remove stale candidate/pending/superseded descriptions from the verified area's current reference, document every supported key/directive/command/API with defaults/ranges/scope/precedence, real examples, configuration/reload/security/error/rollback behavior and honest remaining limitations. Review examples against the verified source and tests; explicitly label source-reviewed examples not executed verbatim. Update the manual index, configuration/CLI references as applicable, and record explicit clickable manual links in the relevant macroarea section of ROADMAP.md and STATUS.md with exact verified commit, CI and benchmark artifact. Checklist: [x] implementation, [x] functional/security tests, [x] closing benchmark, [x] final manual sign-off (mark only when actually done). Keep historical implementation notes in status/roadmap, not as current user instructions. Never advance a macroarea merely because CI is green if documentation sign-off is missing. A docs-only closure commit may use [skip ci] when no executable code/tests changed; do not rerun the expensive benchmark just to publish prose. Continue updating docs and tests during development as before.


## Reverse Proxy — macroarea CLOSED (2026-12-11)

- [x] Implementation
- [x] Full functional/security/compatibility regression
- [x] Fixed original paired benchmark
- [x] Separate post-benchmark documentation sign-off

Verified source [effdaf6](https://github.com/StefanoV1989/Phrunner/commit/effdaf6400a153ad8d131f9521265b0779a5b807), [full regression and paired benchmark](https://github.com/StefanoV1989/Phrunner/actions/runs/48729861944), [public CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48729861925), [raw results](https://github.com/StefanoV1989/Phrunner/actions/runs/48729861944/artifacts/16494790895). Verified SAKER_REVERSE_PROXY_OK, SAKER_REVERSE_PROXY_STREAM_OK, SAKER_REVERSE_PROXY_WEBSOCKET_OK, ws/wss, proxy_future_is_indirect and five managed dual ingress variants. Original fixed baseline 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db: ping C25 RPS -0.559%, p95 -3.977%, p99 -13.028%; ping C100 -0.491%, +0.809%, +0.855%; route C25 -0.696%, +0.736%, +1.646%. All gates green; previous failed run retained, no causal proof or feature-on benchmark claim. [Manual](https://github.com/StefanoV1989/Phrunner/blob/feat/static-http-semantics/docs/manual/proxy.md), [config reference](https://github.com/StefanoV1989/Phrunner/blob/feat/static-http-semantics/docs/manual/configuration.md), [index](https://github.com/StefanoV1989/Phrunner/blob/feat/static-http-semantics/docs/manual/README.md) consolidated from source and tests; examples reviewed but not executed verbatim. Remaining production soak and managed WS acceptance tracked; no stable release claim. Next macroarea: Load Balancing, complete all code and tests before one final full gate; at most optional lightweight midpoint, no routine native regression. Documentation-only closure [skip ci].


## Load Balancing — macroarea CLOSED (2026-12-11)

- [x] Implementation
- [x] Full functional/security/compatibility regression
- [x] Fixed original paired benchmark
- [x] Separate post-benchmark documentation sign-off

Verified source [f117c48](https://github.com/StefanoV1989/Phrunner/commit/f117c48246075a6c37b5cee7084a1a4bec4eee89), [full regression and paired benchmark](https://github.com/StefanoV1989/Phrunner/actions/runs/48733312500), [CLI](https://github.com/StefanoV1989/Phrunner/actions/runs/48733312535), [raw results](https://github.com/StefanoV1989/Phrunner/actions/runs/48733312500/artifacts/16495114513). SAKER_LOAD_BALANCING_OK, weighted_distribution, quarantine_and_stale_completion, proxy WS and five managed dual ingress variants passed. Original fixed baseline 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db: ping C25 RPS -1.180%, p95 -1.203%, p99 -5.993%; ping C100 +0.573%, -0.355%, -1.400%; route C25 -0.869%, +0.893%, +1.634%. All gates green. [Manual](https://github.com/StefanoV1989/Phrunner/blob/feat/static-http-semantics/docs/manual/load-balancing.md), [configuration](https://github.com/StefanoV1989/Phrunner/blob/feat/static-http-semantics/docs/manual/configuration.md), [index](https://github.com/StefanoV1989/Phrunner/blob/feat/static-http-semantics/docs/manual/README.md) consolidated; source-reviewed examples not executed verbatim. Feature-on throughput and grouped SSE/WS soak remain release acceptance; no production readiness claim. Next macroarea protected internal file delivery, then HTTP/3 QUIC, optional process/cron, installer/migration/update, production-ready operational acceptance, final security hardening/continuous security testing and release. Preserve prior approved scope and one closing gate per macroarea. Documentation-only [skip ci].
