<div align="center">
  <img src="branding/tensekai-mark.png" width="192" height="192" alt="Tensekai Server — three isolated execution layers, orbital streams and segmented targeting ring">

  <h1>TENSEKAI SERVER</h1>
  <p><strong>転世界</strong></p>
  <p><strong>Another World. Another Level of Performance.</strong></p>
  <p>Reincarnate · Isolate · Execute</p>

  [![License: MIT](https://img.shields.io/badge/License-MIT-D4A017?style=flat-square)](LICENSE)
  [![Rust](https://img.shields.io/badge/Server-Rust-0F1113?style=flat-square)](https://www.rust-lang.org/)
  [![PHP](https://img.shields.io/badge/Runtime-PHP%20%2F%20Zend-2FB7A7?style=flat-square)](https://www.php.net/)
  [![Status](https://img.shields.io/badge/Status-Pre--release-D4A017?style=flat-square)](docs/STATUS.md)

  [Preview builds](https://github.com/StefanoV1989/Phrunner/releases) · [Builds and tests](https://github.com/StefanoV1989/Phrunner/actions) · [Roadmap](ROADMAP.md) · [Brand assets](branding/TENSEKAI.md)
</div>

> **Status: active development / pre-release.** Tensekai Server is the project’s new public identity. The repository slug, historical artifacts, executable names and configuration identifiers remain unchanged during the migration. No stable production release has been published. Earlier development snapshots, internal identifiers and benchmark artifacts belong to this same project, not to a predecessor product. Packaging and command names are transitional; examples retain actual executable, API and configuration identifiers until the release migration. Independent security review and production acceptance remain outstanding.

## About Tensekai Server

Tensekai Server is a general-purpose web server and reverse proxy written in Rust, designed for applications of any technology stack, with optional native PHP execution through the embedded Zend Engine. PHP runs in Zend, not as translated Rust code. Classic request mode preserves the PHP request lifecycle without PHP-FPM; an explicit persistent application adapter is experimental.

This default branch is an earlier development snapshot. Newer managed master/satellite hosting, native database pooling, TLS/ACME, reverse proxy, load balancing and protected download work is tracked on the [active development branch](https://github.com/StefanoV1989/Phrunner/tree/feat/static-http-semantics) and its [implementation manual](https://github.com/StefanoV1989/Phrunner/tree/feat/static-http-semantics/docs/manual). Features described there are not automatically included in default-branch preview binaries.

Development is AI-assisted under project-owner supervision. Published test and benchmark results are tied to the exact measured source revision; they do not establish production readiness or universal performance superiority.

## The Tensekai concept

**Tensekai (転世界)** is a coined Japanese-inspired name combining the idea of transition (転) with world (世界). The project's developing runtime architecture uses a vocabulary inspired by parallel worlds:

| Concept | Role in the architecture |
|---|---|
| **Tensei** (転生) | Reincarnation and renewal of execution state. |
| **Sekai** (世界) | A PHP fiber together with its execution context. |
| **Isekai** (異世界) | A runtime unit grouping execution worlds. |
| **Kami** (神) | The supervisor that orchestrates runtime units. |
| **Madosho** (魔導書) | The configuration concept, named after a grimoire. |

These names describe the evolving architecture, not a promise that every component is available in the default-branch preview. The classic PHP lifecycle and the experimental persistent runtime remain distinct. Consult the documentation and revision-specific tests before deploying.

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

## Development workflow and hot deployment

Tensekai Server is not PHP-FPM internally: it embeds the PHP/Zend runtime in Rust instead of forwarding FastCGI requests. Classic mode deliberately preserves the familiar full-request PHP lifecycle. Each PHP request starts and shuts down independently; the next request sees newly deployed PHP source when OPcache timestamp revalidation is enabled (the supplied php.ini uses `opcache.validate_timestamps=1` and `opcache.revalidate_freq=0`). Use atomic file replacement or an atomic deployment procedure. Immutable OPcache settings require a restart/cache invalidation. Native resources, extensions and process-wide state still require normal operational monitoring.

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

Create the private generation marker (`printf 'initial\\n' > .phrunner-generation` in the application root). Copy [compat/phrunner.php](compat/phrunner.php) into your private `bootstrap/phrunner-compat.php`. Then wrap your existing `public/index.php`:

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

The same index runs under normal PHP/FPM using the portable fallback. In Tensekai Server persistent mode the native functions are available before Composer: `phrunner_run_once` executes during worker bootstrap and returns its result; `phrunner_on_request` registers one callback for subsequent requests. In classic mode and FPM both callbacks run on each request. No second entrypoint. The callback receives method, uri, query, cookie, body and server; returns an explicit status, headers and body tuple. A bare include of an arbitrary router is not automatically safe. Use application-specific request cleanup. The worker recycles after 10,000 callbacks, invalid result or generation replacement; restart the process after code/ini/vendor deployment. No native SAPI sessions, uploads, php://input, arbitrary output/exit or streaming in this mode. See [contract](docs/PERSISTENT-CALLBACK-EXPERIMENT.md).

### Laravel example

[Single-index Laravel example](examples/laravel/index.php) uses the standard Laravel HTTP kernel with the compatibility helper. It is for the stateless synthetic benchmark only, not a generic production adapter. The original measured [historical adapter](benchmark-preflight/php/phrunner.php) and workflow remain available for reproducibility. The numbers below were measured using the previous separate-bootstrap adapter, not the new native registration API; no speedup from that API is claimed yet.

## Historical verified benchmark — Laravel 12.75.0

The following measurements predate the Tensekai rebrand and the newer Isekai runtime experiments. They are retained for reproducibility, not presented as current release performance.

[Successful public run 47456557442](https://github.com/StefanoV1989/Phrunner/actions/runs/47456557442), 4 shared logical CPUs, C25, 5,000 fixture routes, median of two opposite-order rounds. Same ordinary Laravel app and dependency lock for all PHP arms. Tracing JIT enabled and checked via HTTP, immutable OPcache, no response cache. Exact response/body and DB checks passed. Rust uses a separate implementation of the synthetic workload, not identical framework internals. Results are not capacity or security guarantees.

| Endpoint | FPM | FrankenPHP classic | Tensekai Server classic | Tensekai Server persistent | Laravel Rust | Persistent / FPM |
|---|---:|---:|---:|---:|---:|---:|
| Ping | 2,269 | 2,140 | 2,696 | 12,101 | 95,788 | 5.33x |
| Route | 2,243 | 2,138 | 2,632 | 11,158 | 98,226 | 4.97x |
| Middleware | 2,204 | 2,099 | 2,636 | 11,026 | 86,450 | 5.00x |
| User | 867 | 787 | 1,019 | 2,254 | 13,363 | 2.60x |
| Search | 738 | 634 | 792 | 1,362 | 7,359 | 1.84x |
| CRUD | 967 | 891 | 1,082 | 1,909 | 2,798 | 1.97x |

Ping memory (raw container cgroup usage): FPM 55.7 MiB, FrankenPHP 73.8, Tensekai Server classic 58.3, Tensekai Server persistent 140.4, Rust 35.7. Persistent mode is faster but retains application memory. PHP cannot be expected to match native Rust merely because the server is written in Rust.

## Optional native TLS (v0.2 candidate)

Configure PEM files outside the application root:

```toml
[server.tls]
certificate = "/etc/phrunner/tls/fullchain.pem"
private_key = "/etc/phrunner/tls/key.pem"
```

The same instance accepts HTTPS directly, using rustls. The classic PHP SAPI reports HTTPS and the request scheme from the actual transport, not a forwarded header. The candidate remains loopback-only; multi-domain routing, certificate automation, public hardening and independent review remain gates. The TLS implementation is pending CI verification.

## Databases

- MySQL: stock PDO/MySQLi; experimental opt-in native Rust/mysqlnd pool, with physical session reset, discard on uncertainty and no write replay. See [protocol and constraints](docs/MYSQL-PROTOCOL.md).
- PostgreSQL: embedded stock `pdo_pgsql` and `pgsql` extensions, using libpq. Direct PDO DSNs are unchanged. The release candidate adds real PostgreSQL integration tests; the v0.2 candidate adds a bounded Rust-native session pool with explicit ROLLBACK/DISCARD ALL; the transparent PDO adapter and alias registry are not implemented. See [PostgreSQL](docs/POSTGRESQL.md).
- SQLite: stock PHP extensions. Other trusted ABI-matched ZTS extensions may be configured explicitly; no arbitrary extension auto-loading.

## Release scope

[Current status](docs/STATUS.md) · [Roadmap](ROADMAP.md) · [SAPI](docs/SAPI-COMPATIBILITY.md) · [Architecture](docs/PERSISTENT-RUNTIME-DESIGN.md).

MIT licensed. Developed with AI assistance and developer supervision. No private framework source is included. Security and compatibility claims are limited to tests actually performed.
