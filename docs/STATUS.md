# Current verified status

- [v0.2.0-rc.1](https://github.com/StefanoV1989/Phrunner/releases/tag/v0.2.0-rc.1) published from [successful CI 47478205906](https://github.com/StefanoV1989/Phrunner/actions/runs/47478205906): classic SAPI, single-index persistent callbacks, HTTP isolation, TLS, direct PostgreSQL PDO/pgsql, native exclusive PostgreSQL session pool, experimental MySQL transport.
- Public Laravel historical benchmarks are documented in README. The new native inline comparison is a separate workflow; do not claim results before it succeeds.
- v0.3 candidate: reset Zend execution deadline per logical callback; host allowlist, config schema/path checker and extended multiworker/hot-deploy tests. Pending CI.

Remaining: transparent PostgreSQL PDO/libpq integration; native multi-domain edge/supervisor and live reload; full persistent application isolation (sessions, uploads, streaming and arbitrary state); hardening for public network exposure and independent security review. Trusted loopback only, no production-ready guarantee.
