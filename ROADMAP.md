# PHrunner — roadmap and architectural decisions

Status: experimental, not production ready. Updated 2026-12-04. This is the durable handoff for future chats. Read this file, README, git log and latest Actions results before changing code. Do not restart the design or assume pending features are implemented.

## Goal and constraints
Universal, framework-independent Rust HTTP application server for PHP. Default full PHP request startup/shutdown, no persistent PHP application objects, no application changes. Aim to reach or exceed Workerman throughput without losing FPM-style isolation and hot deploy; stretch goal Laravel Rust. No response cache in the uncached benchmark. Never claim no leaks merely from ZTS. Do not publish proprietary Ariel code or credentials. PHP source and Composer vendor remain outside the runtime binary under applications/<name>/; only explicit public files served. Linux x86_64 first. Static Zend ZTS embedded into Rust with glibc dynamic support for optional ABI-matched extensions, explicit extension allowlist, no arbitrary auto-loading. Composer install is an explicit deployment operation.

## Architecture
Internet -> Tokio/Hyper HTTP server -> bounded dispatch queue -> dedicated OS threads, each with Zend ZTS context -> full request lifecycle (php_request_startup / execute / php_request_shutdown) -> response. No PHP-FPM, CGI subprocess, PHP CLI worker, application state persistence or PHP built-in HTTP server. Native services must survive PHP request shutdown, not share zvals or mutable application state. A blocking PDO query still occupies one PHP thread. Protect source, secrets, traversal/symlinks; cap queues/body/response; log/timeout and supervisor. Default loopback until security validated.

## Current checkpoint — 2026-12-04
Native mysqlnd VIO integration and Linux signalfd graceful shutdown verified in fully green run 47276692891. Native normal nonpersistent PDO uses same-process Rust pool through bounded in-memory channel; four physical sockets reused for 1210429 benchmark sessions, zero discards, confirmed drain. One/four-worker isolation tests passed. C25 user/search/CRUD 9357.74/5567.27/1855.13 RPS; historical controls on other runners are directional only. Native I/O optimizations verified green in run 47281676314: c25 user/search/CRUD 9750.89/5922.15/1873.67 RPS, 1250927 reused sessions on four sockets, no discards, clean drain. Sampled profile shows reset+schema+charset restore ~169 us per sampled session, auth+reply ~69 us, 89.9% immediate FFI reads. Direct mysqlnd connect_handshake hook verified green in run 47289875875: 1276407 direct authentications/reused sessions on four physical sockets, zero discards, clean drain; all security and PDO tests passed. C25 user/search/CRUD 8950.93/6263.01/2187.41 RPS. Profile auth 0.371 us, checkout 140.911 us, three reset/restore phases 191.911 us; previous auth+reply 69.165 us and checkout 35.031 us. Faster credential verification did not eliminate the acquisition cost. User throughput decreased 8.2%, search increased 5.8%, CRUD increased 16.7% across different runners, not causal; CRUD tail latency worsened. Immediate clean-lease acquisition and experimental fixed three-command reset batch verified green run 47291907024, c25 11181.01/6558.97/1969.47 RPS, 1422267 reused sessions, four sockets, zero discards and clean drain. Batch remains opt-in, default sequential. Sampled checkout 52.789 us, batch restore 97.633 us, 51.75% ready acquisitions. Short same-run sequential control lower throughput on all three endpoints but single round only. Next profile SAPI and investigate direct physical socket transport, tune pool/thread counts, maintain mandatory reset. See STATUS.md and HOSTING-ROADMAP.md.

## Stages (ordered; no fixed dates)
- P0: roadmap, minimal embedded PHP ZTS / Tokio runtime, sample app, reproducible source build, CI smoke and benchmark, downloadable Linux package. Validate headers, query, body, cookies, concurrent isolation, hot edit. Status: initial scope verified in CI; see STATUS.md.
- P1: full SAPI compatibility (POST form/multipart, uploads, stream output, errors, server vars, cookies, sessions, path handling, TLS/reverse proxy trust, controlled deploy, crash handling), PHP extension matrix, OPcache hot reload. Validate WordPress, Symfony, Laravel fixtures without source changes. Static release with common extensions; ABI-matched extra extensions via configured directory. Composer install/deploy tooling later.
- P2: MySQL first and only for the initial performance experiment. Once measured and optimized, add PostgreSQL protocol/pool compatibility before the production release. Build native Rust pool first, then protocol-compatible local MySQL listener for existing PDO/mysqlnd; no required PHP code changes. Pin one backend connection to a logical session (including the whole transaction); mandatory reset on return, discard uncertain sessions, prepared statements, last insert ID, charset, error and metadata semantics, timeouts, backpressure, auth and per-app credential isolation. Credentials never compiled in or exposed to PHP environment or logs. Require secure remote transport. No query replay for uncertain writes. Redis/Memcached remain later optional service integrations, PostgreSQL implementation is deferred until the initial MySQL performance gate; SQLite pooling is out of scope. Rust async I/O does not make blocking PDO async. Public CI measures PHrunner itself only; historical comparisons preserved, no more external-runtime comparisons.
- P3: own PHrunner HTTP and MySQL CRUD benchmarks, including direct and pooled path on same fixture, same SQL/payload/database, warmup, repeated samples, throughput, p50/p95/p99, errors, CPU/RSS, resource leak and session isolation. No response cache. Build a simple local benchmark command and compiled package. Goal: reach Workerman-class performance and compete with Laravel Rust on equivalent real work; no guaranteed multiplier. Do not use public CI to benchmark or disclose proprietary Ariel.
- P3b: AFTER production readiness and user supplies a separate PRIVATE repo containing Ariel, perform matched CRUD with MySQL on same runner/data/SQL/result semantics, Eloquent vs Laravel Rust ORM, pinned versions and equal resources. Three final variants: (1) Ariel unchanged on PHrunner, (2) Ariel + optional runtime_once/native optimizations, (3) Laravel Rust. Fetch Laravel Rust in that private CI, never copy Ariel or private results to public repo. Keep optional variant separately identified. Local option must be easy to run.
- P4 (OPTIONAL ONLY AFTER EXTERNAL RUNTIME BASELINE AND PROFILING): native Rust bootstrap data cache, e.g. runtime_once(key, callback, dependencies) returning independent immutable data, scoped by app/release; runtime_request_once for per-request values. No PHP objects, closures, PDO handles or zvals persisted across request shutdown. Cache route tables, configuration, DI definitions, autoload metadata; invalidate at deploy, singleflight, bounded memory, safe serialization and fresh PHP reconstruction. Optional native PDO bridge avoiding socket and protocol overhead (full PDO semantics), cooperative Fiber integration only with explicit compatibility/isolation. Investigate snapshot/copy-on-write only as separate experiment. Native HTTP response caching explicitly opt-in, separate benchmarks, strict auth/invalidation. Do not enable persistent bootstrap by default or silently weaken isolation. User explicitly wants no required PHP code changes. Preserve runtime_once as optional for final private three-way benchmark; defer until external architecture is complete.
- P5: packaging, compatibility/security audit, long-running soak and documented production readiness. Mandatory release gate before real workloads: secure HTTPS/TLS and trusted proxy settings, native memory/FFI and thread safety review, PHP SAPI compatibility, dependency and CVE scans, fuzzing HTTP/MySQL framing, resource caps and overload, database transaction/session cleanup and reconnection tests, path/symlink and source disclosure tests, authorization isolation, graceful shutdown/restart and deploy, monitoring, privilege separation, reproducible signed/checksummed packages, documentation, regression tests and independent security review where feasible. No guarantee of zero vulnerabilities. Do not label production ready just because CI passes or a benchmark is fast. Linux arm64, macOS/Windows only after Linux verified. MIT for own code subject to third-party license notices, PHP license and bundled libraries compliance.

## Optional process supervisor (after core and DB compatibility)
PHrunner's standard HTTP path is embedded Zend only, not Workerman behind a proxy. Preserve Workerman's own listener and direct HTTP/WebSocket access by default. A future opt-in process supervisor may launch trusted administrator-configured PHP CLI commands (e.g. Workerman, Laravel queues, scheduled workers), monitor PID/process group, uptime, CPU/RSS, exit status and logs, restart with bounded exponential backoff, and gracefully stop/drain on shutdown. Proposed CLI: `phrunner process start --name NAME -- php SCRIPT ARG...` (or another trusted executable), `phrunner process stop|restart|status|logs NAME`, `phrunner process list`. Store exact argv and working directory, no shell expansion by default. See docs/PROCESS-SUPERVISOR.md; no web-exposed shell or automatic execution of arbitrary requests. Use systemd for supervising PHrunner itself; avoid recursive restart loops and do not claim that a reverse proxy makes Workerman faster. Reverse proxy only when required for HTTPS/routing, not part of core performance optimization. Keep independent services optional; no Workerman dependency in normal PHrunner.

## Hosting and configuration
Per-instance TOML with application root, public directory, PHP ini, listen IP/port, thread and admission limits; legacy CLI preserved. Ship default config. Current loopback-only guard. Existing panel-managed Nginx/Apache reverse proxy is supported deployment goal after trusted forwarding/TLS hardening; no forced replacement. Standalone direct 80/443, dedicated IP binding, TLS/SNI and virtual-host/edge routing are later release milestones. Provider mode must isolate tenants using separate processes and OS identities/sandbox, not just directory paths or Zend request isolation. Same binary per instance, distinct configs and roots. See docs/DEPLOYMENT.md.

## Product mission
Make conventional PHP deployment attractive by combining native HTTP/concurrency and persistent infrastructure with isolated PHP requests and release-aware hot deploy. PHP source and vendor remain outside the binary. Optimize actual matched workloads rather than claiming PHP is always faster than Rust/Go; Rust/Go can also deploy without downtime using rolling/blue-green releases. Preserve no-mandatory-PHP-changes default, public reproducible benchmarks, and a strict production gate.

## Handoff
Record each completed step with commit, CI link, measured data and known failures here or in docs/STATUS.md. Never report a build or benchmark successful unless logs establish it. Prefer Actions artifacts/releases to committing binaries. Public Actions standard runners are normally free within GitHub policy; not unlimited abuse or larger runners. Keep public CI independent of private Ariel.

Handshake bypass checkpoint: run 47284528446 failed link due to missing mysqlnd_connection.h macros. Correct header and strict C implicit-declaration flag added; validation pending, no performance claim.

Handshake bypass retry: run 47286075963 built successfully but SIGSEGV in mysqlnd connection factory. Upstream conn_data setter retains pointer (VIO setter copies); fixed dangling stack table by process-lifetime static method table and exact original pointer restoration. Pending CI, no test bypass.

## Standalone replacement and performance continuation (requested 2026-12-04)
See [HOSTING-ROADMAP.md](docs/HOSTING-ROADMAP.md) for detailed standalone/edge/reverse proxy/provider architecture, per-tenant process/UID isolation, optional restricted .htaccess migration, cached compiled rewrite/config with atomic reload, release pinning, TLS and production gates. User wants no mandatory Apache/Nginx or control panel, multi-domain and optional multi-IP, arbitrary HTTP upstream proxy, hot reload, and plug-and-play PHP before optional runtime_once. Continue transparent performance profiling (SAPI lifecycle/HTTP allocations, DB actor/transport, thread/pool tuning, static filesystem), then implement hosting features in stages with per-feature overhead tests. Existing single-app fast path stays available; no public/private benchmark conflation or proprietary Ariel data. No feature implemented by this documentation update.

User approved native rewrite syntax instead of partial Apache/Nginx emulation, simple per-site route file plus admin TOML, compile once and atomically reload on changes. See HOSTING-ROADMAP.md. Maintain classic-style per-request PHP lifecycle as standard, optional runtime_once deferred; compare fairly against FrankenPHP classic and worker separately. No claim that worker mode necessarily leaks, or that PHrunner cannot leak. No runtime changes in this checkpoint.

## Next measured optimization and documentation (2026-12-04)
Route design updated: exact PHrunnerFile name (no dot or extension), Title-case commands, uppercase [L,QSA] flags, simple line rules plus proposed When { ... } blocks. Automatically discover per application private root in both standalone and hosting; tenant edits do not require administrator intervention. Admin controls vhost/UID/root/TLS/limits, independent security policy. Per-site atomic reload, no PHP restart. No engine-on directive. See REWRITE-SPEC.md and DOCUMENTATION-ROADMAP.md; design only, not implemented. Documentation must be complete/versioned and shipped alongside features, with parameter/CLI/mode/rewrite references and tested examples. Next iteration adds sampled SAPI lifecycle/HTTP queue+marshal+response timing and removes redundant HTTP input body Vec copy via Bytes ownership. Independent profile CI for ping, 172/5000 route construction, middleware; native DB sampled profile also emits worker timings. Regular benchmark unprofiled. No PHP request lifecycle or database behavior changes. Pending CI; next use measured data to prioritize transport/HTTP allocations. 

## PHrunnerFile invalid configuration policy (approved 2026-12-04)
Keep last valid routing snapshot on invalid edit. If first file is invalid with no valid snapshot, ignore entire file and use built-in front controller by default, not HTTP 500. Automatically recover on valid edit. Append sanitized timestamped file/line/column diagnostics to PHrunnerFile.errors.log in each private app root; tenant-scoped, no truncation, safe append, rotation and deduplication. Admin restrictions always enforced; tenant-only rules in invalid initial file cannot be enforced, document warning and optional strict admin policy. No runtime implementation yet. See REWRITE-SPEC.md.

## Verified SAPI checkpoint (2026-12-04)
Run 47294647248 (62740ae) green, HTTP Bytes body ownership and 256 KiB regression, lifecycle profile, all 60 native DB samples. C25 11271.18/6592.04/2000.96 RPS, four sockets, 1425902 reused sessions, zero discards. Separate synthetic diagnostic profiles show PHP startup/execution/shutdown ping 9.228/32.962/21.410 us, route172 10.574/52.127/18.238 us, route5000 15.513/757.753/44.678 us, middleware 9.093/33.061/22.891 us. Large route fixture rebuild dominates; not real framework performance. Rust marshal ~2-3 us and response ~1 us. Next prioritize measured MySQL transport/actor scheduling and matched pool/thread sweep before additional SAPI micro-optimization; investigate exclusive socket lease with same correctness guarantees. Do not skip Zend lifecycle, reset, or make runtime_once mandatory. Profile queue includes waiting, not CPU cost. PHrunnerFile design remains documentation-only. See STATUS.md.

## Physical transport experiment (pending CI)
Native direct auth now has explicit PHRUNNER_NATIVE_PHYSICAL=1 option: exclusive physical backend leased to owning PHP thread, validated incremental framing, no query actor/duplex, async reset only after clean COM_QUIT. Existing actor remains default and reference. CI physical full benchmark and short same-run actor control, strict physical counts, all prior tests. No speedup claim before verification; review parser equivalence/failure paths and wider soak. See STATUS.md.

## Verified physical transport and next sizing experiment
Run 47303187377 green: C25 user/search/CRUD 10735.84/6624.72/2156.48 RPS, 1418659 reused sessions, four sockets, zero discards, clean drain. Short same-run actor control 11128.46/6411.01/1958.18 RPS; physical favors CRUD but not every endpoint, unequal sample counts/order. Keep both transports; actor still default. Next same-run thread/pool sweep (see STATUS.md, pending CI), then protocol fault injection/soak and compatibility, followed by hosting milestones. No change to mandatory isolation/reset or optional runtime_once deferral. PHrunnerFile still design only.

## Verified sizing and runner investigation
Run 47306906358 green; physical wins all 18 sizing endpoint comparisons, 8/8 best tested on that runner. Logs show cloud changed AWS us-east-1 to Azure eastus with same image; large slowdown also in independent PHP and pool probes. Exact root cause unresolved. Next CI captures CPU/quotas/pressure/toolchain/hash and fixed-work before/after probes, tests 4/4 through 16/16 plus repeat baseline, 8/8 short soak and first physical socket fault tests; pending verification. Keep actor default and production gate unchanged. See STATUS.md.

## Verified larger sizing and next recovery gate
Run 47309706351 green, physical 16/16 C25 9243.65/6913.96/2368.91 RPS, all scripted faults and 180s soak passed. Runner AMD EPYC 9V74 differs from earlier Xeon 6975P-C and EPYC 7763; fixed CPU probe stable within run. Next C50 sweep to 32/32 plus asymmetric pairs and repeated 12/12, 360s physical soak, real active MySQL connection kill and transaction rollback/reconnection for both transports. Pending CI, no default change. See STATUS.md.

## Verified MySQL checkpoint and next gate
Run 47316006777 green: real active MySQL transaction failure/recovery both transports, 96 sizing samples, six-minute soak. Physical C50 24/24 14547.98/10651.09/3657.22 RPS; 32/32 4019.18 CRUD RPS. Stop indiscriminate sizing. Next commit shares framing parser, tests write-half failure and real lost COMMIT acknowledgement, makes physical the experimental native default with explicit actor fallback at startup; pending CI. After green proceed SAPI compatibility and PHrunnerFile (exact filename retained, more than rewrite), then hosting, reverse proxy, PostgreSQL (exclusive physical sessions, reset, failure/no replay, native PDO compatibility and matched benchmarks); no automatic failover/replay on query errors. See STATUS.md.

## Verified MySQL default and SAPI compatibility checkpoint
Run 47320913706 green: shared parser, write error, real lost COMMIT ACK and recovery both modes, physical native default verified; C50 record CRUD 4520.17 RPS, no unexpected discard, six-minute soak. Move focus to P1 SAPI. First compatibility gate tests HTTP metadata, Basic auth, duplicate headers, multipart uploads and cleanup, sessions, methods, chunked input, response status/HEAD and error isolation. Pending CI. Streaming, path normalization, proxy/TLS trust and real framework fixtures still open. PHrunnerFile remains next design/implementation block, then hosting/reverse proxy/PostgreSQL. See STATUS.md.

## Multi-database aliases and tenant-scoped pools (2026-12-04, planned)
User requests multiple independent native database connections per app, virtual hostnames such as database1/database2 in standard PDO DSNs, mixed MySQL/PostgreSQL, and unchanged direct PHP networking for nonmatching endpoints (including MongoDB extensions and localhost). Adopt [DATABASE-REGISTRY.md](docs/DATABASE-REGISTRY.md) as the authoritative target architecture. Current singleton exact-endpoint env native MySQL is still the implementation; preserve legacy compatibility, explicit alias opt-in, fail closed for matching failures, no DNS rewriting or mid-session retry. Introduce typed per-instance registry and MySQL aliases after SAPI/PHrunnerFile and before hosting pool integration; hosting separates site-specific registry/credentials/UID/process, followed by reverse proxy and PostgreSQL adapter with mixed-driver tests. Preserve full CI and security gates. Configuration syntax in specification is illustrative, not implemented.

## Distribution and database priority (2026-12-04, approved direction)
Native Linux installation is primary; Docker is optional and must use the same runtime, with a maintained Dockerfile and automated verified Docker Hub releases. See [DOCKER-ROADMAP.md](docs/DOCKER-ROADMAP.md). Plan local development via Compose (generic PHP/Laravel and private Ariel), linux/amd64 then tested arm64, bind mounts/hot reload, explicit container networking, non-root, graceful stop and supply-chain gates; do not publish yet. MySQL is first native database priority including multi-alias registry; PostgreSQL deferred until after MySQL registry/hosting/reverse proxy as a separate adapter research/benchmark/optimization phase. Do not infer faster driver from unrelated workload/hardware; describe validated capabilities, not unsupported superiority. Direct stock PHP drivers remain usable. SAPI run 47325177985 completed successfully on code commit 49ebfde; documentation-only subsequent commits do not alter the tested runtime. Docker support remains planned.

## SAPI phase 1 verified; path policy gate pending
Run 47325177985 green on 49ebfde: real SAPI fixture, MySQL recovery and six-minute soak. C25 7127.81/5303.74/1599.63 RPS on EPYC 9V74, runner variance and CRUD tail latency require matched comparison for attribution. Next shared path normalization, protected paths, atomic confined static open, upload abort/size and output limit tests. Pending CI. Then implement bounded streaming and PHrunnerFile using shared path policy, framework fixtures and multi-DB MySQL registry as planned. Do not weaken production/tenant boundaries. See STATUS.md.

## Unified static/PHP request dispatch and execution scope (latest decision 2026-12-04)
User rejects mandatory explicit static mode: normal server automatically serves existing authorized public static files in Rust, and executes approved PHP entrypoints including nested /api/index.php, preserving private application root. No required root index.php; pure static sites start without PHP ini/Zend/workers/native DB. Mixed static requests never enter PHP lifecycle; investigate safe lazy PHP initialization on first dynamic request vs existing once-per-process startup. See [STATIC-SITES.md](docs/STATIC-SITES.md). Implement optional PHP startup and nested script policy, safe HTML index, MIME, 404/HEAD, bounded streaming, range/cache and tests. No automatic server Rust/WASM execution; browser WASM served as bytes, trusted native applications via reverse proxy. Next discrete checkpoint after path-policy CI green, before PHrunnerFile; MySQL-first/hosting/Docker plan unchanged. All proposed, not implemented.

## Standard multi-site web server (latest decision 2026-12-04)
No mandatory hosting mode switch: standard installed server supports one or multiple virtual hosts with arbitrary administrator-approved application roots/public directories, optional PHP and per-site DBs. Keep direct single-app local shortcut. Default Authorization forwarding with per-site opt-out; preserve Basic/Bearer, no secret logging or duplicate ambiguity. See [SERVER-INSTALLATION.md](docs/SERVER-INSTALLATION.md) for configuration, isolation, hot reload, panel migration, and matched performance gates. Supersedes mandatory mode distinctions; implementation pending. Existing path CI remains running; docs-only change.

## Unified virtual-host deployment contract (latest clarification)
One official server/configuration model for native Linux, Docker, local single site and multi-site; no public standalone or hosting mode flag and no mandatory applications directory. Existing positional/direct instance startup retained only as transitional internal regression/benchmark mechanism until vhost replacement is validated. Support coexistence behind Nginx on private alternate port, clean host public edge after gates, distinct IP bindings without wildcard conflicts, and one-site config with same vhost schema. Safe trusted-proxy policy and matched IPC/proxy performance tests. See SERVER-INSTALLATION.md. Path CI 47328879961 green on 9952162; next code checkpoint unified static/PHP dispatch and Authorization policy, no new runtime change in this docs commit.

## Path gate verified, unified dispatch next
Run 47328879961 green (9952162). Implement unified static/PHP dispatch, optional PHP startup, nested explicit entrypoints and Authorization policy in next code checkpoint; pending CI. Streaming and PHrunnerFile next. PHP execution still requires trusted app deploy tree; no hostile tenant support claim. Separate PHanel control panel planned after stable admin interface, not a runtime dependency; optional Ariel bootstrap reuse remains a distinct post-core experiment, see [PHANEL.md](docs/PHANEL.md).

## Framework neutrality and public portfolio scope (latest decision 2026-12-04)
PHrunner must be a standalone, independently useful open-source web server/runtime, not an Ariel companion. User explicitly parks PHanel and abandons Ariel-specific integration; remove Ariel integration/private comparison from planned deliverables (historical benchmark notes remain historical). No required framework modifications, custom PHP calls, framework-specific runtime hooks, proprietary code/data or dependencies. Optional generic runtime_once research is also out of current roadmap; do not pursue persistent application bootstrap or zvals. Prioritize conventional PHP compatibility and normal PDO; configured aliases/entrypoints and standard deployment config are acceptable, not source changes. Public reproducible fixtures: Laravel, Symfony, CakePHP, WordPress and plain PHP, pinned supported versions, real routing, authentication, forms/uploads, sessions, errors, DB CRUD/transactions, static assets, Composer and deploy/OPcache behavior. Include framework-specific installation/rewrite examples without modifying application core, CI and documented compatibility matrix; do not claim every framework works until tested. Benchmark equivalent public workloads against PHP-FPM+Nginx, FrankenPHP classic (worker mode separately labeled), Workerman where equivalent, same runner CPU/RAM/PHP/DB/HTTP settings, warmup, correctness, errors, RPS, p95/p99, CPU/RSS and raw reproducible data. Separate engine-only synthetic benchmarks from actual framework workloads. Use representative open source sample apps without proprietary information; document AI-assisted development honestly, architecture, limitations and security decisions. MySQL-first, PostgreSQL separate, unified vhost deployment, Docker, existing CI and production gates unchanged. PHanel parked as independent idea, no repository or implementation requested.

## Unified dispatch verified; explicit PHP flush streaming pending
Run 47332824809 green; new SAPI and MySQL checks passed. EPYC 7763 C25 5053.96/3886.26/1047.27 RPS, runner variance and lower CRUD vs earlier same CPU model warrant matched regression measurements before speed claims. Next explicit flush streaming, bounded channel/backpressure/error semantics, no Zend lifecycle bypass; pending CI. After green review streaming/failure paths, static bounded streaming/range, then PHrunnerFile. Framework-neutral scope unchanged.


## 2026-12-06 owner-approved additions (current handoff)

These supplement/supersede earlier design assumptions, not implemented features: [verified status](docs/STATUS.md), [automatic persistence/event-driven deploy/opt-in cache](docs/NEXT-RUNTIME-DESIGN.md), [multi-PHP 7.4 and all 8.x compatibility target, direct native path and performance gates, artifact matrix and Docker](docs/MULTI-PHP.md), [hosting, SakerFile last-good fallback, TLS/ACME and panel-ready management](docs/HOSTING-CONTROL-PLANE.md), [future SakerPHP identity and exact saved vector](branding/README.md). Do not rename repository/runtime or publish new brand yet. Core audit, focused fixes and measured performance gates precede release. Maintain direct in-process Zend path, no forced edge hop for single-site; EOL legacy compatibility never equivalent to security support. No mandatory FPM or external web server for target. All configs use shared validated management core suitable for future SakerPanel.


## 2026-12-07 — general-purpose web server scope

See [HTTP-FEATURE-ROADMAP.md](docs/HTTP-FEATURE-ROADMAP.md) for the owner's clarified goal: compete with Apache and Nginx for static, PHP and non-PHP reverse-proxy workloads, without building a cPanel monolith. Approved additions and recommended protocol/security features are distinguished from deferred proposals. No mandatory external proxy, DNS, mail, database or PHP initialization on static-only sites. Product naming remains open; do not rename the repository or executable without explicit approval. This documentation-only checkpoint does not modify the PHP INI migration candidate tested by run 47713247852.


## Owner scope confirmation — 2026-12-07

All HTTP features in HTTP-FEATURE-ROADMAP.md are approved implementation deliverables, including native load balancing and HTTP/3/QUIC. Explicitly exclude FastCGI proxy and WAF (not deferred work). DNS, mail, FTP and database servers remain independent services, not built into this web server. Preserve baseline security protections. Keep optional features inactive unless configured. Product name is provisional: owner is considering a neutral alternative to SakerPHP/Saker, wants to retain the original falcon mark and palette if possible; no rename authorized. See branding/README.md.


## Owner-mandated performance preservation (2026-12-07)

Native PHP performance is a release requirement, not a marketing assumption. Preserve the existing direct in-process Rust/Zend/DB path and classic lifecycle; do not force an extra HTTP proxy, PHP-FPM, generic middleware stack, per-request configuration parsing, disabled-feature allocations, global locks or database initialization for static/proxy-only sites. Optional feature rules are compiled into immutable snapshots and take a minimal disabled path; mandatory isolation, admission and protocol safety never get bypassed to inflate numbers. Feature-enabled costs are measured separately (compression, TLS, rate limits, logging, proxy, etc.), not confused with the existing uncached results. Keep historical measurements tied to exact source/build, do not replace them with incomparable data.

Each HTTP-path change must have matched prior/candidate feature-off measurement on the same runner with identical SDK, dependencies, fixture, worker count, limits, CPU and DB configuration, alternating runs; verify body/status/errors, RPS, p95/p99, CPU and RSS where applicable. Initial lightweight screening flags >5% median RPS loss or >10% p95 increase for investigation; thresholds are noise screens, not acceptable permanent regression or owner-approved loss. Repeat noisy runs and profile unexplained differences; no stable promotion until resolved or explicitly reviewed by owner. Add full classic/persistent Laravel and real MySQL/PostgreSQL direct/pooled matched regression gates before release; static, proxy and managed transport separately. Preserve 32-worker prior benchmark controls. No promise of literally zero overhead with active optional features. SakerPHP remains the provisional name; no rebrand.


## Public CLI naming

Use `saker` as the public server command. Retain internal phrunner names temporarily for existing builds, tests and historical benchmark attribution. Package the direct alias without a wrapper process; separate management alias `saker-master` is transitional until the unified management CLI is implemented. No repository rename or approved logo replacement.


## Installer command collision guard

First-install preflight must detect pre-existing `saker`/`saker-master` names in PATH and standard installation directories, including non-executable and dangling links, without running unknown binaries or overwriting files. Future verified ownership manifest and atomic no-clobber installation required; upgrades/uninstall remove only owned files. Explicit private absolute path fallback; no automatic rename or replacement. Separate trademark clearance and package namespace verification before release.


## INI source preservation checkpoint

Keep explicit site overrides in a stable private file instead of treating each generated effective PHP.ini as the next source. Legacy full-template capture, repeated upgrade tests, offline administrator-policy overlay/conflict rejection and atomic exclusive output are the next management-only candidate (see PHP-CONFIG-MIGRATION.md). Actual runtime validation/locked policy enforcement, managed version activation and rollback integration still required. Wait for native inventory and performance gate before advancing the runtime-dependent path.


## Native INI validation checkpoint

After combined inventory/override/performance CI 47717049748 passed, add an isolated native portable startup check with exact PHP version, shared restricted grammar and registry readback. Keep it outside HTTP dispatch. Initial screen passed throughput/p95, but ping C25 p99 increased 13.5%; repeat/profile as needed and add p99 acceptance to full release gate. Do not claim complete INI semantic validation or activate migrations yet.


## Opt-in managed pre-deploy portable INI guard

Before spawning a generation, the isolated catalog-managed site may set `validate_portable_ini=true` in its master site record. It parses the protected administrator-owned INI using the restricted flat grammar, passes only reviewed portable settings to the exact registered PHP runtime's `--ini-check` through bounded stdin, drops to reserved UID/GID 65534, clears environment, limits resources, and imposes a ten-second wall deadline. Failed validation prevents readiness/publication and leaves the previous healthy generation active. The initial launch and restart also use the guard when enabled. Existing default behavior is unchanged when false. Require an actual PHP configuration and nonempty portable subset; do not enable on static-only sites. Nonportable settings are not semantically checked by this guard; native extensions, full policy enforcement and integrated generation of migration revisions remain separate. Trusted runtime artifacts only; not a hostile-code sandbox. No per-request work. Hot-switch regression now checks preserved prior generation after invalid timezone, changed memory/precision on success, rollback and other-site isolation.


## Managed INI guard checkpoint

Native portable startup CI 47722840698 passed including paired performance screen. Opt-in pre-generation validation now under test; invalid portable values must leave active generation unchanged. Retain separate configuration composition/approval and full-policy/extension checks; no validation inside HTTP dispatch.


## Managed revision staging checkpoint

Pre-deploy guard CI 47726316403 green. Add explicit root-only staging of generated effective PHP.ini and worker revision without changing the live marker. Verify actual activation, retained custom values, new defaults, no-clobber and unchanged other site. Future work: live-catalog integration, verified inventory/baseline packages, full policy/extension checks and operator-approved publication. No per-request work.


## Release benchmark publication (owner requirement)

Do not promote a stable release until the exact candidate has reproducible comparative benchmarks. See docs/RELEASE-BENCHMARKS.md for matrix, provenance, raw data, feature-off/on and immutable release association. Report failures and limitations; maintain historical attribution. Live catalog staging and actual native inventory discovery candidate pending combined CI; remaining full semantic policy, runtime package identity, and approved activation integration remain separate.


## Managed extension INI inventory checkpoint

Live catalog staging CI 47731939944 green. New candidate discovers built-in plus approved selected ordinary shared module INI names at exact target startup, with checksum and identity verification. Test native extension policy lock on activation and missing approved module rejection. Keep arbitrary nonportable override migration blocked pending reviewed semantics; no general extension validation or release claim. No per-request processing added.


## Managed policy readback checkpoint

Both managed inventory CI branches green. Retain parallel independent two-version test and command spelling, verify selected artifacts again before probe, and reject missing or mismatching explicitly locked registry values in actual worker startup. No new per-request checks. Full arbitrary extension semantics, verified baseline packages, and operator-approved publication remain open; release benchmark and security gates unchanged.


## Controlled PHP revision approval checkpoint

Policy readback CI 47740463920 green. Add protected receipt only after successful stage, explicit root approval with stale-source/catalog and artifact digest checks, cooperative per-marker publication lock and atomic marker update. Supervisor retains authority for actual readiness/rollback. No request-path work. Continue toward verified runtime/default packages and reviewed directive policies, then public ingress/TLS/ACME. Full release benchmarks and audit still required.


## Runtime package verification checkpoint

Approval CI 47743310469 passed on identical retry; retain first latency failure. Add strict local runtime manifest, exact binary/default checksums, protected executable and version/inventory probe, immutable catalog package pin and automatic source/target baseline selection when pinned. Keep legacy unpinned explicit staging compatibility. Package installation/signing/download and complete semantic policy remain separate. No per-request work; comparative release benchmark gate unchanged.


## Local runtime installation checkpoint

Runtime pin CI 47746845730 green. Add trusted local package installer with content-addressed immutable files, native unprivileged startup validation, additive catalog lock and atomic desired revision publication. Verify pinned automatic defaults and rollback with real two-site integration. Signed distribution/download and broader semantic policy remain future work, not silently removed. Keep all prior gates and release benchmark provenance.


## Unified CLI and immutable performance reference

Owner requires only `saker php ...` for public PHP commands. Combined package dispatches to internal runtime or management binary via startup-only exec; retain internal compatibility. Keep the original fixed paired regression baseline 4f446dc7006d7b8d6c10e1817e3bbeecc186c3db, never advance it per feature. Check fixture equality and archive provenance. Final release comparison and README results remain mandatory. Runtime-install CI still pending when this candidate was prepared.


## Corrected single public CLI name (owner clarification)

SakerPHP is the project name; `sakerphp` is the executable, without a space. Supersedes historical `saker`, `saker php` and `saker-master` public naming proposals. Keep all implemented subcommands, internal binaries, and fixed original benchmark gate. Updated launcher, packaging, tests, preflight and user documentation; CI pending.


## TLS rotation checkpoint

Runtime install and sakerphp CLI green. Begin TLS lifecycle with root-only validated certificate rotation through existing generation handoff, preserving rollback and other sites; see docs/TLS-ROTATION.md. ACME account, challenge, issuance, automatic renewal and public ingress remain open. Signed PHP distribution and nonportable semantic policy remain on roadmap. Fixed baseline unchanged.


## ACME lineage reconciliation checkpoint

TLS rotation CI green. Add idempotent renewal deployment against trusted existing ACME/Certbot lineage, refuse stale or unchanged issuance under site lock, example scheduled renewal service/timer. No native ACME account/challenge/first issuance yet; public ingress and real ACME end-to-end testing remain required. No automatic timer installation or HTTP-path work. Preserve all PHP distribution and security/benchmark requirements.


## HTTP-01 challenge checkpoint

ACME reconciliation CI 47989419219 green. Add unprivileged dedicated HTTP-01 responder with explicit host/webroot mapping, protected bounded token files and strict request framing, separate loopback listener and systemd example. Certbot webroot issuance can use a separately configured external public edge; built-in public ingress, initial TLS activation and native ACME account/issuance still open. Test local token publication/removal and isolation, no actual CA claim. Keep original fixed native regression baseline and all prior functionality.


## Public HTTP ingress checkpoint

HTTP-01 CI 48000739680 green. First ingress step: explicit opt-in public port 80 on independent unprivileged bounded challenge listener with optional HTTPS redirect, strict configured host and origin target, no PHP or proxy fallback. Keep loopback default. Direct public HTTPS socket handoff and ordinary HTTP site routing next; retain security audit gate and original fixed benchmark reference. No production readiness assertion.


## Public HTTPS handoff checkpoint

Public HTTP ingress CI 48004712400 green. Add explicit public_tls supervisor mode requiring isolated catalog-managed hot-deploy sites with resource limits; original TCP descriptor delivered to worker, no reverse proxy. Separate readiness acknowledgment prevents older incompatible runtime from silently passing. Direct native listeners and raw handoff remain loopback-only. Test non-loopback client, source address, certificate rotation, SNI/Host isolation and negative config; no per-request optional middleware. Ordinary HTTP application forwarding, initial ACME issuance, public CA end-to-end, IPv6 and security audit remain open. Fixed original benchmark gate unchanged.


## Public HTTP application handoff checkpoint

Public HTTPS CI 48018223234 green. Add explicit public_http mode with isolated catalog-managed hot-deploy site constraints and distinct worker readiness, preserving original TCP descriptor and real client IP. Public HTTP/TLS currently mutually exclusive per master instance; integrate dual listener and ACME/redirect per-host routing next. No automatic port takeover or production promotion. Retain fixed original benchmark and audit gate.


## Dual public ingress checkpoint

Public HTTP handoff CI green. One supervisor now supports primary public HTTPS plus distinct secondary HTTP listener; explicit per-site http/https transport, isolated separate generations, bind both before readiness, management uses site endpoint. Next: per-host HTTP ACME/redirect arbitration and same-host HTTP+HTTPS with shared application configuration and safe generation publication, then first issuance and staging-CA end-to-end. Retain all signed runtime distribution, HTTP features and fixed baseline/audit requirements.


## Unified HTTP policy checkpoint

Dual ingress CI 48071322580 green. Add per-TLS-site HTTP-01 webroot and optional HTTPS redirect on shared HTTP listener, no PHP fallback, original application descriptor fast path preserved. Same-host HTTP+HTTPS application transport, HTTP-site ACME and initial issuance remain next steps. Preserve fixed baseline, security audit and all other roadmap features.


## First certificate issuance checkpoint

Unified HTTP policy CI 48081471034 and CLI 48081471026 green. Add explicit root-only `sakerphp tls issue` for an already running dual-ingress TLS site with a short-lived bootstrap certificate; derive all DNS aliases from protected master config, use the external Certbot webroot client with fixed CA endpoints, offline plan and staging dry-run, and reuse guarded renewal publication. No automatic live request in CI; actual public CA, native ACME client, HTTP-only-to-HTTPS activation and same-host dual application transport remain open. No request-path changes or stable promotion. Fixed benchmark baseline unchanged.


## Same-site dual application transport checkpoint

First issuance orchestration CI 48166768213 and CLI 48166768223 green. Add explicit transport="both" in dual public master, one site process/cgroup/route slot and both original TCP sockets. Distinct readiness protocol prevents legacy worker acceptance; scheme and local port derived from socket, never forwarded headers; cache entries segregated by scheme/port. Initial checkpoint deliberately rejects redirect and ACME policy on dual application sites until per-request challenge arbitration is implemented. No stable promotion. Full fixed baseline gate and dual-site integration pending.

## Dual application HTTP-01 checkpoint

Dual transport and cache fix CI 48194958170 green. Add protected ACME webroot for transport="both", per-request challenge before normal routing even on persistent HTTP connections, no TLS challenge fallback, unique webroot per site, explicit worker capability handshake. Redirect remains HTTPS-only transport policy. No real CA issuance or automated initial TLS activation yet. CI pending; immutable original benchmark baseline unchanged.

## Initial TLS activation checkpoint

Dual site ACME regression 48207384539 passed. Candidate first certificate activation uses explicit initial_tls=true with transport="both" and acme_webroot. Pending worker refuses HTTPS at the socket endpoint; first validated certificate reconcile uses hot deploy, subsequent renewals retain expiry comparison. No downgrade to pending on revision replay. CI includes locally trusted certificate, invalid key and isolated site behavior; does not represent public CA issuance. Native client and real staging validation remain open.

## Native ACME client checkpoint

Initial TLS activation verified by CI 48216021910. Candidate management-only Rust ACME integration uses instant-acme 0.8.5, protected account state, HTTP-01 and existing rotation. Certbot optional explicitly. --renew checks remaining validity; native scheduled renewal and real local ACME CA issuance/renewal tests remain next. Staging cannot publish. No runtime request-path changes, no stable release claim.

## Native scheduled renewal checkpoint

Native ACME client regression 48226192931 passed. Candidate `tls renew-all` processes explicit per-site `acme_email` enrollment, checks expiry, continues after per-site operational failure, reports nonzero aggregate status. Example systemd timer uses twice daily checks with random delay and no overlapping service instances. Operator explicitly installs/enables; installer automation and real CA issuance/renewal tests remain open. No stable promotion.

## Required ACME renewal policy and SakerPanel delegation

Approved feature: before completing the HTTPS macroblock, implement duration-relative renewal and ACME Renewal Information (ARI) with percentage fallback, persistent retry/backoff and observable renewal status. Automatic renewal is enabled by default globally and for every SakerPHP-managed ACME certificate/site (including first issuance when enrolled); manual/external certificate management remains excluded until explicitly migrated. Allow global and per-site opt-out without losing the existing certificate or disabling HTTPS. Default strategy: ARI where supported, otherwise renew at two-thirds of the leaf's actual validity interval, not a fixed 30 days. Explicit percentage mode allows a validated per-site override (percentage of total certificate lifetime elapsed, not remaining; support short-lived certificates). Use actual X.509 notBefore/notAfter, conservative safety margin, rate limits and earlier urgent CA renewal where policy permits. Persist one randomized ARI target within the CA window, honor retryAfter, use replacement certificate identifier when supported, and avoid unnecessary orders. Implement deterministic offline policy tests and real local ACME lifecycle tests before declaring HTTPS done.

Future SakerPanel/control-plane feature: global administrator enable/disable of automatic renewal (default on), default strategy/percentage and permitted per-site settings; administrator can manage centrally or delegate renewal settings and manual renewal requests to authenticated hosting customers, restricted to their own site/satellite. Admin retains override and revocation; delegation itself defaults to off until authorized. Customer toggles must use the shared authenticated management API with scope checks, revision concurrency, audit and rate limiting; never grant root access or expose private keys/ACME credentials. Panel displays expiry, next check/estimated renewal, strategy, progress, last result and failure alerts. Backend policy work belongs to HTTPS now; panel UI, live management authorization and installer integration remain future milestones. See docs/HOSTING-CONTROL-PLANE.md and docs/TLS-ROTATION.md. No runtime code change in this roadmap checkpoint.

## Required automatic certificate failover (manual primary + ACME fallback)

Approved HTTPS macroblock feature: support three explicit per-site certificate modes: native ACME managed (automatic renewal on by default), manual/external only, and manual/external primary with optional managed Let's Encrypt fallback. Manual fallback is opt-in, not automatically enabled for existing manual certificates. Preserve separate protected primary and standby certificate/key identities and metadata. Pre-issue and verify the fallback before primary expiry using configurable preparation lead time (proposed default 14 days, bounded by actual validity and CA guidance); never wait for expiry to start an order. Prefer a currently valid, authorized primary certificate and switch automatically to a valid, hostname-covering fallback when the primary expires or is explicitly marked unusable; do not silently bypass revocation/pinning/administrator prohibitions or weaken TLS policy. Define an advance activation margin and deterministic clock handling. Reuse native ACME, ARI/percentage renewal policy, protected publication, rollback and hot deployment. Do not apply the existing longer-expiry reconciliation rule to primary-vs-standby selection: each lineage has its own lifecycle. Keep the standby renewed while required, preserve manual priority on standby renewal, and automatically restore a newly uploaded and fully validated manual certificate if auto-restore is enabled (default on). If both certificates are invalid, fail closed for HTTPS and raise an urgent alert; never serve another site's certificate or downgrade to plaintext. Support all configured aliases, protected unique keys, concurrency and durable state/restart recovery, no order or file I/O in normal HTTP request path. Validate DNS/CAA eligibility and HTTP-01 reachability; warn if fallback is unavailable, never guarantee CA success. Test expiry boundary, failed issuance, invalid replacement, activation/rollback, renewed standby, manual restore, restart, simultaneous updates, per-site isolation and unchanged other sites. Implement after configurable ACME policy/ARI and before final HTTPS lifecycle validation. SakerPanel exposes mode, fallback opt-in, lead time, restore setting, both certificate expirations and active source, next renewal, warnings and audit; delegate only within administrator-granted site scope. Panel UI and authenticated delegation remain future control-plane work. No code implementation in this documentation checkpoint.

## Configurable ACME renewal candidate

Scheduled renewal CI green. Implement global and per-site acme_renewal table (default on for enrolled ACME; global veto; strategy ari or percent; elapsed lifetime 50..90 default 67), X.509 validity and safety margin. Native issuance receipts scope ARI lookup and replaces to known production account lineage, persist randomized schedule and CA refresh time. Pre-receipt or imported certificates use fractional fallback until native issuance. Hourly example timer. Offline policy tests and full CI pending; real CA/ARI tests, durable retry/backoff, failure notifications, failover and future panel delegation remain required.

## Mandatory documentation with every roadmap milestone (owner requirement)

Do not defer docs to the end. [Current implementation manual](docs/manual/README.md) is the canonical parameter, syntax and example reference. Every implementation change must update its relevant manual page(s) in the same commit/PR: exact supported directives, flags, TOML keys, CLI parameters, public PHP functions and environment variables; type/default/range/scope, precedence/conflicts, prerequisites/permissions, reload/restart effects, working examples, errors, security constraints, migration/rollback and status. Update tests for documented examples and link CI; no feature is done before code, relevant functional/security tests and documentation are complete; the full performance gate is mandatory at macroarea closure. Retain historical design notes as such, never treat them as current syntax. Track reference/example gaps explicitly and add automated schema/grammar/example coverage before release. See [documentation gate](docs/DOCUMENTATION-ROADMAP.md). Initial manual covers existing core, SakerFile/cache, worker/master/edge schemas, CLI, PHP versions/extensions/INI, native pools, hot deploy, TLS/ACME. ARI remains current CI candidate; retry/alerts, failover and later HTTP/proxy/process/installer features must extend docs as they land. Documentation examples source-reviewed, not independently executed in this checkpoint.

## Persistent renewal retries and observability candidate

Configurable policy CI green. Add protected per-leaf (or pending) retry state before automatic CA order, exponential backoff with bounded jitter and durable outcome, journal expiry/pending/failure events and offline --status for single/all enrolled sites. Keep valid active certificates; no automatic bypass of backoff under urgency. Manual reference [TLS](docs/manual/tls.md) and [CLI](docs/manual/cli.md) updated. Candidate CI pending. CA error Retry-After integration, reuse of already issued material after publication failure, delivery of alerts to future panel/mail/webhook and complete CA lifecycle/failover remain open; do not equate journal events with delivered external notification.

## Issued certificate recovery checkpoint

Retry/status CI green. Candidate automatically reuses persisted native production issuance material after failed publication, with per-lineage protected receipt bound to accepted leaf and exact master/worker config digests, file digests and existing native issuance receipt. Never bypass validation; a changed same-leaf configuration or corrupt receipt requires administrator review, no automatic order. A different accepted leaf begins a fresh lifecycle. Expired/near-expiry recovered material is ineligible; new order only after retry policy. Expected source verified under publication lock. Documented in [TLS manual](docs/manual/tls.md). CI pending; local/public CA lifecycle, CA error Retry-After, notification delivery and failover still required. No new TOML/CLI settings.

## Native CA Retry-After checkpoint

Issued-material recovery CI green. Candidate intercepts native CA HTTP error Retry-After before library error conversion; support seconds and HTTP-date, durable per-lineage per-environment deadlines, no local 24h cap on CA delay. 429/503 absent or invalid header uses one hour. Native requests including manual issuance, staging and ARI respect applicable deadline; local recovered certificate publication remains allowed. Offline --status reports deadline. No new TOML or CLI keys. Tests/manual updated; CI pending. Verify real CA transport and cross-lineage/shared CA rate-limit behavior before release; external Certbot independent. Next automatic manual certificate failover, local CA lifecycle and notification delivery. Documentation gate applies.

## Manual certificate failover — first implementation checkpoint

CA Retry-After CI green; monitor ping C25 p99 +10.60% against original baseline. First candidate implements explicit opt-in per-site acme_fallback config with protected manual primary and optional administrator-provisioned standby, preparation threshold 14 days, activation margin 75 minutes, auto_restore=true, offline plan and explicit apply using existing validation/publication. Separate lineages permit shorter valid replacement; ordinary acme_email enrollment/issue conflicts. Unknown active leaf, missing/invalid standby, or pending marker cannot silently switch. No native standby issuance, timer integration or fail-closed server behavior yet; these are mandatory subsequent steps, along with standby renewal/recovery, live supervisor acceptance, notification delivery and CA interoperability. See [TLS manual](docs/manual/tls.md). CI pending. All new parameters and CLI examples documented.

## Native standby preparation checkpoint

Selector CI green. Candidate explicit tls failover --prepare obtains and validates first native standby when preparation due, if administrator standby paths omitted; independent native lineage, backoff, CA Retry-After and recovery, private atomic standby.json. No change to accepted worker certificate during preparation. --plan/--apply use protected managed standby, native system trust independent of custom manual CA. Global/site automatic renewal veto honored for preparation. No automatic standby replacement/renewal or timer in this checkpoint. Next: independent renewal including active older standby recognition, orchestration of prepare/selection, fail-closed expiry enforcement, actual CA and live failover tests; external notifications still open. See [manual](docs/manual/tls.md). CI pending.

## Independent standby renewal checkpoint

Native standby preparation CI green. Candidate --prepare renews existing native standby using effective global/site ARI/elapsed lifetime policy, persisted retry/recovery and CA holds, even with a healthy manual primary or active fallback. New standby must extend prior expiry and pass system trust/aliases/key; atomic pointer replacement archives previously committed pointer by leaf fingerprint. --plan/--apply recognize prior committed active standby and refresh to latest (manual restore priority unchanged). No automatic scheduling in this checkpoint; phase next periodic orchestration, fail-closed expiry, live CA/acceptance tests and external alerts. No new flags or TOML keys. [TLS manual](docs/manual/tls.md) updated. CI pending.

## CI cadence: functional checkpoints and macroarea performance gates (owner requirement)

Supersedes earlier per-feature paired benchmark requirements. Every normal code push retains the existing build, public CLI, functional, isolation/security and compatibility regressions, plus documentation changes. The expensive paired native performance screen and its artifact upload run only on an explicit macroarea checkpoint: add `[benchmark]` to the push commit message (without `[skip ci]`), or select `benchmark: true` on workflow_dispatch where available. Ordinary pushes and default manual dispatch skip only those two performance steps; a functional green is not a benchmark result. Run the macroarea gate on its final exact candidate before promotion or advancing to the next macroarea. Record RPS/p95/p99, provenance and CI link in STATUS.md; if regression gate fails, investigate and fix before promotion. The benchmark comparison remains against immutable original commit `4f446dc7006d7b8d6c10e1817e3bbeecc186c3db`, never the previous feature or macroarea. Do not accumulate tolerance. Benchmark fixture equality, paired methodology, 32 PHP threads, thresholds and final release benchmarks remain unchanged. An explicit exceptional benchmark can be triggered earlier if hot-path changes or suspected regressions warrant it. Documentation and tests remain mandatory per feature; no skipped benchmark may be called a verified performance result. HTTPS/TLS/ACME including failover is the current macroarea; its closing benchmark is still mandatory.

## Scheduled failover checkpoint

Independent standby renewal CI green. Candidate hourly renew-all prepares/renews native standby under existing CA policy and retry; independent local failover-all selector every five minutes via opt-in systemd examples, plan/status offline, apply automatic switch/refresh/restore only configured fallback sites. Same-site locks and source guards retained; failures isolated, no local selection veto from CA disable. No new TOML keys. Test/manual updated. Ordinary CI skips benchmark per owner macroarea policy. Next explicit expiry fail-closed guard, live CA/supervisor acceptance and timer validation, alerts, HTTPS closing benchmark against fixed original baseline. No release claim.

## Optional TLS expiry enforcement checkpoint

Scheduled failover CI green; owner chose conventional browser behavior by default with opt-in worker [server.tls] reject_expired=true. Strict resolver refuses new leaf selection before notBefore or at/after notAfter, disables session resumption and early data for strict TLS only; no HTTP request-path work. Direct and managed worker TLS supported, existing connections drain normally; missing cert pending remains closed. Rotation preserves field via existing revision clone. No full revocation/chain validity guarantee. Tests/manual updated; CI pending, benchmark at HTTPS macroarea closure. Next actual ACME lifecycle/alerts and final gate.

## TLS notification outbox checkpoint

Expiry integration passed on prior runner, remaining old regressions still in progress at branch start. Candidate opt-in master tls_notifications directory/hook, persistent sanitized events, dedup, independent bounded root administrator delivery hook with retry and status, optional timer. No bundled provider, no HTTP-path work. Early focused master integration before PHP SDK. Docs/tests updated; CI pending. Next controlled real ACME lifecycle and deployment acceptance, then HTTPS closing benchmark; external provider setup and actual systemd installation require operator verification.

## Controlled real ACME CA integration checkpoint

TLS notifications and expiry CI green. Candidate pinned Pebble test container uses real HTTP-01 with isolated local DNS and ephemeral API trust, shares issuance and persistence code; only cfg(test) uses alternate connector/directory. Tests issue/renew with account restoration, real ARI and replaces, key/chain/aliases, recovery and standby archive. Focused CI before SDK. No production CA URL/trust overrides. No public config changes. CI pending; still verify actual supervisor activation with CA-issued chain and public staging in a deployed test host, then closing fixed-baseline benchmark. No production-ready claim before required verification.
