# PHrunner — Rust-powered PHP application server

PHrunner embeds PHP 8.5 ZTS (Zend Engine) in a Rust/Tokio/Axum HTTP server. Run existing PHP applications in classic request mode without PHP-FPM, or explicitly opt into a persistent application adapter. PHP code still executes in Zend; it is not translated into Rust.

**Release candidate, experimental / trusted loopback deployments only.** Public Internet exposure, arbitrary application-state isolation in persistent mode, full multi-tenant virtual hosting, transparent PostgreSQL pooling and security review are not complete. Do not use it as a production Nginx replacement yet.

## Quick start

Linux x86_64, Ubuntu 24.04 or compatible. Download the tarball and checksum from [Releases](https://github.com/StefanoV1989/Phrunner/releases), or unzip the `phrunner-linux-x86_64` artifact from a fully successful [build](https://github.com/StefanoV1989/Phrunner/actions). Verify the tarball checksum and extract.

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

## Isolated site instances

The v0.3 candidate adds `server.hosts = ["example.com"]` (in the `[server]` table) to reject requests for unknown hosts before PHP/static dispatch, and `phrunner --check-config /etc/phrunner/site.toml` for schema/path validation. This is not a full runtime or certificate check. Use one non-root service per site with a separate loopback port, PHP ini and credentials. See [deployment](deployment/README.md) for an example edge with multiple domains. The host check and extended lifecycle tests passed in CI 47487105802.

## Native virtual host edge (v0.4 candidate)

`phrunner serve --config /etc/phrunner/phrunner.toml` starts the Rust host router without loading Zend. Use [example global configuration](deployment/phrunner-edge.toml) and [systemd unit](deployment/phrunner-edge.service); each backend remains a separate PHrunner service, preferably a separate Unix account. `phrunner check-sites --config PATH` validates routing config; SIGHUP replaces only the host map atomically and retains last-good routes on invalid input. Listener/TLS/limit changes require restart. Unknown hosts are rejected. Both upstream and listener are loopback-only. The current edge buffers request/response, does not support WebSocket upgrades, CONNECT or SSE, and is not a public production gateway. Candidate CI tests routing and reload. Backend service lifecycle is administered by systemd, not automatically spawned by the edge.

## Development workflow and hot deployment

PHrunner is not PHP-FPM internally: it embeds the PHP/Zend runtime in Rust instead of forwarding FastCGI requests. Classic mode deliberately preserves the familiar full-request PHP lifecycle. Each PHP request starts and shuts down independently; the next request sees newly deployed PHP source when OPcache timestamp revalidation is enabled (the supplied php.ini uses `opcache.validate_timestamps=1` and `opcache.revalidate_freq=0`). Use atomic file replacement or an atomic deployment procedure. Immutable OPcache settings require a restart/cache invalidation. Native resources, extensions and process-wide state still require normal operational monitoring.

Persistent mode is explicitly different. Put only stable worker initialization (Composer autoload, framework boot and immutable configuration) in `phrunner_run_once`. Put request construction, authentication, middleware, routing, controllers, models, response generation **and the necessary per-request cleanup** inside `phrunner_on_request`. Framework-specific cleanup belongs in a `finally` block after dispatch, including rollback/disconnection of outstanding database leases and clearing mutable request-scoped state. Returning a response does not automatically reset arbitrary application globals, singletons or static properties. No second entrypoint or changes to framework vendor code are required for the documented synthetic Laravel example. The compatibility helper runs the same callbacks once per request on ordinary PHP/FPM.

A live worker cannot safely replace already loaded PHP classes/functions or its bootstrapped objects merely because a file changed on disk. Restart the instance after persistent-mode source/vendor/config deployment. The generation marker recycles worker state, not necessarily the process-wide OPcache. Normal file-based hot deployment applies to classic mode, not arbitrary persistent application changes. Never assume persistent mode has FPM's isolation or leak characteristics. Use classic mode when the application cannot implement and validate request cleanup.

## Optional persistent bootstrap — one entrypoint

Enable the mode explicitly in the existing configuration:

```toml
[php]
ini = "/opt/phrunner/php.ini"
entrypoints = ["/index.php"]
persistent = true
```

Create the private generation marker (`printf 'initial\n' > .phrunner-generation` in the application root). Copy [compat/phrunner.php](compat/phrunner.php) into your private `bootstrap/phrunner-compat.php`. Then wrap your existing `public/index.php`:

```php
<?php
require_once dirname(__DIR__).'/bootstrap/phrunner-compat.php';

$app = phrunner_run_once(static function () {
    require_once dirname(__DIR__).'/vendor/autoload.php';
    return require dirname(__DIR__).'/bootstrap/app.php';
});

phrunner_on_request(static function (array $request) use ($app): array {
    // Handle the request using your application's lifecycle and reset state.
    return [
        'status' => 200,
        'headers' => ['Content-Type: application/json'],
        'body' => json_encode(['ok' => true], JSON_THROW_ON_ERROR),
    ];
});
```

The same index runs under normal PHP/FPM using the portable fallback. In PHrunner persistent mode the native functions are available before Composer: `phrunner_run_once` executes during worker bootstrap and returns its result; `phrunner_on_request` registers one callback for subsequent requests. In classic mode and FPM both callbacks run on each request. No second entrypoint. The callback receives method, uri, query, cookie, body and server; returns an explicit status, headers and body tuple. A bare include of an arbitrary router is not automatically safe. Use application-specific request cleanup. The worker recycles after 10,000 callbacks, invalid result or generation replacement; restart the process after code/ini/vendor deployment. No native SAPI sessions, uploads, php://input, arbitrary output/exit or streaming in this mode. See [contract](docs/PERSISTENT-CALLBACK-EXPERIMENT.md).

### Laravel example

[Single-index Laravel example](examples/laravel/index.php) uses the standard Laravel HTTP kernel with the compatibility helper. It is for the stateless synthetic benchmark only, not a generic production adapter. The original measured [historical adapter](benchmark-preflight/php/phrunner.php) and workflow remain available for reproducibility. The benchmark below uses the native registration API.

## Verified benchmark — Laravel 12.75.0 (v0.3, 32 workers)

[Public benchmark run 47529647811, successful 32-worker job](https://github.com/StefanoV1989/Phrunner/actions/runs/47529647811/job/145703746491). Exact v0.3 candidate binary from [green CI](https://github.com/StefanoV1989/Phrunner/actions/runs/47487105802), four shared logical CPUs, 32 PHP workers per runtime, PHrunner native MySQL pool 32, C25/C50/C100, two opposite-order rounds, tracing JIT verified, no response cache. Ordinary Laravel, native single-index API, identical application and DB. The native MySQL pool is used only by PHrunner. The 32-worker job completed all 216 samples. The other two worker-budget jobs failed post-load validation in FPM keepalive arms; the complete sweep is not yet validated. This table reports the best observed persistent result for each endpoint **within the successful 32-worker job**, with all other columns matched at that same concurrency. This is not a universal maximum or a claim that 32 workers are optimal.

| Endpoint | C | FPM keepalive | PHrunner classic | PHrunner persistent | Persistent / FPM | Persistent RAM MiB |
|---|---:|---:|---:|---:|---:|---:|
| Ping | 100 | 2,520.28 | 2,604.91 | 12,246.10 | 4.859x | 260.5 |
| Route | 100 | 2,448.71 | 2,547.34 | 11,718.94 | 4.786x | 372.2 |
| Middleware | 100 | 2,447.35 | 2,520.01 | 11,682.94 | 4.774x | 213.5 |
| User | 100 | 943.37 | 979.10 | 2,277.09 | 2.414x | 375.1 |
| Search | 50 | 762.32 | 745.68 | 1,329.63 | 1.744x | 391.4 |
| CRUD | 100 | 988.88 | 1,134.78 | 2,139.78 | 2.164x | 453.6 |

RAM is raw container cgroup usage (including cache), not peak PHP heap. Full results and benchmark sources: [saturation experiment](https://github.com/StefanoV1989/Phrunner/tree/172ad7cd46684868b6c8b340ec0efce7695a71aa/benchmark-preflight). The initial FPM upstream keepalive policy is under correction, so treat the matched 32-worker comparison as a completed individual job, not a finalized tuning study.

Earlier [v0.2 native inline benchmark](https://github.com/StefanoV1989/Phrunner/actions/runs/47486831819), eight workers/C25, and [historical separate-bootstrap benchmark](https://github.com/StefanoV1989/Phrunner/actions/runs/47456557442) remain available. Do not compare across runner jobs as if they were matched.

## Optional native TLS

Configure PEM files outside the application root:

```toml
[server.tls]
certificate = "/etc/phrunner/tls/fullchain.pem"
private_key = "/etc/phrunner/tls/key.pem"
```

The same instance accepts HTTPS directly, using rustls. The classic PHP SAPI reports HTTPS and the request scheme from the actual transport, not a forwarded header. The candidate remains loopback-only; multi-domain routing, certificate automation, public hardening and independent review remain gates. TLS was verified in [v0.2 CI](https://github.com/StefanoV1989/Phrunner/actions/runs/47478205906).

## Databases

- MySQL: stock PDO/MySQLi; experimental opt-in native Rust/mysqlnd pool, with physical session reset, discard on uncertainty and no write replay. See [protocol and constraints](docs/MYSQL-PROTOCOL.md).
- PostgreSQL: embedded stock `pdo_pgsql` and `pgsql` extensions, using libpq. Direct PDO DSNs are unchanged. The release candidate adds real PostgreSQL integration tests; the v0.2 candidate adds a bounded Rust-native session pool with explicit ROLLBACK/DISCARD ALL; the v0.4 candidate provides an optional PgBouncer session-pooling configuration for ordinary PDO/pgsql; the separate native Rust pool is not transparently wired to libpq. See [PostgreSQL](docs/POSTGRESQL.md).
- SQLite: stock PHP extensions. Other trusted ABI-matched ZTS extensions may be configured explicitly; no arbitrary extension auto-loading.

## Release scope

[Current status](docs/STATUS.md) · [Roadmap](ROADMAP.md) · [SAPI](docs/SAPI-COMPATIBILITY.md) · [Architecture](docs/PERSISTENT-RUNTIME-DESIGN.md).

MIT licensed. Developed with AI assistance and developer supervision. No private framework source is included. Security and compatibility claims are limited to tests actually performed.
