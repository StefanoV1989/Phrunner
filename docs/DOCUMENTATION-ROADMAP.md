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
