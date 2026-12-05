# PHrunner v0.1.0-rc.1

Experimental public release candidate, **not a production Nginx replacement**. Trusted loopback use only.

- Embedded PHP 8.5 ZTS on Rust/Tokio/Axum with classic full-request lifecycle.
- Optional single-index persistent mode: `[php] persistent = true`, native `phrunner_run_once` and `phrunner_on_request`, portable fallback for standard PHP servers.
- Public reproducible Laravel benchmark, original separate-adapter results: 5.33x FPM ping, 4.97x route, 5.00x middleware, 2.60x user, 1.84x search, 1.97x CRUD. The new API has separate correctness tests; these are not fresh performance measurements.
- Stock PostgreSQL PDO/pgsql extensions and isolated integration tests. Experimental MySQL native transport; PostgreSQL native Rust pooling is not implemented.
- Per-instance configuration and example systemd service. No public TLS, multi-tenant vhost supervisor or general persistent SAPI/session/upload/streaming compatibility.

Download the Linux x86_64 tarball and checksum and verify before use. See README and docs for constraints. No claims of arbitrary PHP application isolation, security audit completion, or production readiness.
