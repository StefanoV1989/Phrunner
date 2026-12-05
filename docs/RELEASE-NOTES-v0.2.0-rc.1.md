# PHrunner v0.2.0-rc.1

Experimental public prerelease, Linux x86_64. The binary is the exact checksum-verified artifact from the [successful v0.2 candidate run](https://github.com/StefanoV1989/Phrunner/actions/runs/47478205906), commit e0a5ffccdb2294b45921b4a884eb5fbb89495986.

## Changes since v0.1
- Native Rustls HTTPS listener, with certificate and private key outside the application tree. Real TLS verification, SAPI HTTPS metadata and graceful shutdown tests passed.
- Native bounded PostgreSQL session pool: exclusive leases, ROLLBACK and DISCARD ALL before reuse, dropped or uncertain leases discarded. Real PostgreSQL tests passed for connection reuse, temporary tables, prepared statements, locks, failed transactions, deadlines and concurrency.
- Stock PDO_PGSQL/pgsql integration and existing MySQL, single-index persistent and classic-mode regression suites passed.
- Clarified the development workflow, hot deployment and request cleanup boundaries.

## Limits
Still experimental, trusted loopback only. The native PostgreSQL pool is an internal Rust service, not a transparent PDO/libpq adapter. Multi-domain virtual hosting, public listener hardening and independent security audit remain outstanding. Persistent callbacks are opt-in and require application-specific cleanup. Classic mode remains default.

Download the tarball and checksum together and verify before extraction. Public Laravel benchmarks in README are historical v0.1-era measurements, not fresh v0.2 throughput measurements. No proprietary framework results or source included.
