# PHrunner — Rust-powered PHP application server

PHrunner embeds PHP 8.5 ZTS (Zend Engine) in a Rust/Tokio/Axum HTTP server. Run existing PHP applications in classic request mode without PHP-FPM, or explicitly opt into a persistent application adapter. PHP code still executes in Zend; it is not translated into Rust.

**Release candidate, experimental / trusted loopback deployments only.** Public Internet exposure, arbitrary application-state isolation in persistent mode, full multi-tenant virtual hosting, integrated TLS, transparent PostgreSQL pooling and security review are not complete. Do not use it as a production Nginx replacement yet.

## Quick start

Linux x86_64, Ubuntu 24.04 or compatible. Download the `phrunner-linux-x86_64` artifact from a fully successful [build](https://github.com/StefanoV1989/Phrunner/actions), unzip, verify the tarball checksum, and extract.

```sh
sha256sum -c phrunner-linux-x86_64.tar.gz.sha256
tar -xzf phrunner-linux-x86_64.tar.gz
cd phrunner-linux-x86_64
./phrunner --config phrunner.toml
```

Visit http://127.0.0.1:8080/ping. The demo is included. Run Composer installation separately for your own application. For dynamic library dependencies see `system-libraries.txt` and run `ldd ./phrunner`. Build from source: see [deployment](docs/DEPLOYMENT.md) and `scripts/build.sh`.

## Configure your application

```toml
[server]
listen = "127.0.0.1:8080"
php_threads = 4
max_inflight = 128
[application]
root = "/srv/sites/myapp"
public = "public"
[php]
ini = "/opt/phrunner/php.ini"
entrypoints = ["/index.php"]
```

`./phrunner --config /etc/phrunner/myapp.toml`. Only explicitly approved PHP entrypoints execute; other PHP files are not static assets. Public must be a strict subdirectory of the app root. One application per process. For separate sites use separate loopback ports and service instances. See [service installation example](deployment/README.md). Classic mode remains the default and normal index.php is unchanged.

## Optional persistent bootstrap

Add one line to the `[php]` section:

```toml
persistent_bootstrap = "bootstrap/phrunner.php"
```

Create a private generation marker and a private callback file. The bootstrap is evaluated once per Zend worker generation; the returned function runs per request.

```sh
printf 'initial\n' > /srv/sites/myapp/.phrunner-generation
```

```php
<?php
// bootstrap/phrunner.php — outside the public root.
require_once dirname(__DIR__).'/vendor/autoload.php';
return static function (array $request): array {
    return [
        'status' => 200,
        'headers' => ['Content-Type: application/json'],
        'body' => json_encode(['ok' => true], JSON_THROW_ON_ERROR),
    ];
};
```

The callback receives method, uri, query, cookie, body and server. It must explicitly handle request-local application state and return status, headers and body. The server recycles after 10,000 callbacks, invalid result or generation marker replacement. Restart the process after code/dependency updates, especially with immutable OPcache. Do not assume arbitrary static variables, sessions, uploads, php://input, streaming or shutdown functions are isolated. Use classic mode for unsupported applications. [Contract and limitations](docs/PERSISTENT-CALLBACK-EXPERIMENT.md).

### Laravel

The public reproducible [standard Laravel adapter](benchmark-preflight/php/phrunner.php) uses Laravel's original HTTP kernel, no Octane package or vendor changes. The ordinary public/index.php is not edited; FPM and Nginx remain compatible. The adapter is a **stateless benchmark example**, not a generic production Laravel integration. Copying it does not establish isolation for arbitrary middleware, singleton services or applications. [Benchmark reproduction](benchmark-preflight/DIRECT-PERSISTENT.md).

## Verified benchmark — Laravel 12.75.0

[Successful public run 47456557442](https://github.com/StefanoV1989/Phrunner/actions/runs/47456557442), 4 shared logical CPUs, C25, 5,000 fixture routes, median of two opposite-order rounds. Same ordinary Laravel app and dependency lock for all PHP arms. Tracing JIT enabled and checked via HTTP, immutable OPcache, no response cache. Exact response/body and DB checks passed. Rust uses a separate implementation of the synthetic workload, not identical framework internals. Results are not capacity or security guarantees.

| Endpoint | FPM | FrankenPHP classic | PHrunner classic | PHrunner persistent | Laravel Rust | Persistent / FPM |
|---|---:|---:|---:|---:|---:|---:|
| Ping | 2,269 | 2,140 | 2,696 | 12,101 | 95,788 | 5.33x |
| Route | 2,243 | 2,138 | 2,632 | 11,158 | 98,226 | 4.97x |
| Middleware | 2,204 | 2,099 | 2,636 | 11,026 | 86,450 | 5.00x |
| User | 867 | 787 | 1,019 | 2,254 | 13,363 | 2.60x |
| Search | 738 | 634 | 792 | 1,362 | 7,359 | 1.84x |
| CRUD | 967 | 891 | 1,082 | 1,909 | 2,798 | 1.97x |

Ping memory (raw container cgroup usage): FPM 55.7 MiB, FrankenPHP 73.8, PHrunner classic 58.3, PHrunner persistent 140.4, Rust 35.7. Persistent mode is faster but retains application memory. PHP cannot be expected to match native Rust merely because the server is written in Rust.

## Databases

- MySQL: stock PDO/MySQLi; experimental opt-in native Rust/mysqlnd pool, with physical session reset, discard on uncertainty and no write replay. See [protocol and constraints](docs/MYSQL-PROTOCOL.md).
- PostgreSQL: embedded stock `pdo_pgsql` and `pgsql` extensions, using libpq. Direct PDO DSNs are unchanged. The release candidate adds real PostgreSQL integration tests; the transparent Rust-native pool and alias registry are not implemented. See [PostgreSQL](docs/POSTGRESQL.md).
- SQLite: stock PHP extensions. Other trusted ABI-matched ZTS extensions may be configured explicitly; no arbitrary extension auto-loading.

## Release scope

[Current status](docs/STATUS.md) · [Roadmap](ROADMAP.md) · [SAPI](docs/SAPI-COMPATIBILITY.md) · [Architecture](docs/PERSISTENT-RUNTIME-DESIGN.md).

MIT licensed. Developed with AI assistance and developer supervision. No private framework source is included. Security and compatibility claims are limited to tests actually performed.
