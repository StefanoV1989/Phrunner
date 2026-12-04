# PHrunner — PHP, powered by Rust

**Keep writing PHP. Rethink the runtime.**

PHrunner (PH + runner) is a free, open-source experimental PHP application server built with Rust, Tokio and embedded Zend Engine ZTS. Its mission is to help PHP remain a competitive choice for modern web development: native infrastructure, high concurrency, persistent connections, and the familiar PHP development and deployment workflow.

We aim for Workerman-class performance and ultimately competitive results against native Rust applications on equivalent workloads, without requiring developers to rewrite their existing PHP code, keep application objects alive between requests, or rebuild their application for every update. These are goals, not performance guarantees. PHP source and Composer dependencies stay on disk; the runtime is distributed as a compiled binary.

> **Experimental beta / pre-production. Do not use PHrunner in production, expose it to the Internet, or run untrusted PHP with it.** The MySQL proxy, production security, compatibility and release gates are not complete. A fast benchmark is not a security audit.

## Why this project?

- Preserve the PHP request lifecycle and straightforward deployments, while moving infrastructure into native Rust.
- Embed PHP ZTS in dedicated threads; no external PHP-FPM required for the standard mode.
- Keep database pooling transparent to existing PDO applications, with strict session ownership, reset and rollback. MySQL first, PostgreSQL later.
- Make installation and configuration simple, including existing server infrastructure and eventual standalone HTTPS.
- Keep optional native optimizations separate; no mandatory changes to PHP application code.
- Publish reproducible benchmarks and limitations, not marketing-only speed claims.

## Built with AI, supervised by a developer

The project is developed with AI-assisted code generation and review, under the supervision of a developer with 17 years of PHP experience and experience in other programming languages. We plan extensive automated testing, independent AI-agent reviews, security analysis and community beta testing before and around a production-ready release. AI-generated code is not a substitute for verification; reported results refer only to tests actually completed.

If you believe in this mission, **please star this repository on GitHub**. Stars help others discover the project, attract contributors and reviewers, and support a free tool that can benefit the whole PHP community. Issues, reproducible benchmarks, responsible security reports and contributions are welcome. If you reuse the code, respect the MIT license and applicable third-party licenses and attribution.

## Current development status

The embedded HTTP runtime, request isolation, hot file updates, per-instance TOML, MySQL pool, external wire proxy and opt-in in-process mysqlnd integration have passed CI. Direct native authentication eliminates the synthetic local handshake. The latest verified full 4/4 physical-transport benchmark reused four physical connections for 1,545,057 sessions with zero discards and confirmed drain. C25 throughput: 11,077 user lookups/s, 7,488 joined searches/s, 2,577 transactional CRUD requests/s using ordinary nonpersistent PDO on an AMD EPYC 9V45 runner. Separate same-run C50 sizing samples reached 14,548 / 10,651 / 3,657 RPS at 24/24 and 4,019 CRUD RPS at 32/32; different runner hardware and sample counts preclude direct historical speedup claims. Physical transport is now the experimental native default when PHRUNNER_NATIVE_MYSQL=1 and direct authentication is enabled; PHRUNNER_NATIVE_PHYSICAL=0 explicitly selects the actor. This default change and shared parser are pending CI; no automatic retry or fallback after a failed command. SAPI lifecycle profiling and HTTP request-body ownership optimization passed initial tests. Batched reset remains opt-in; historical results on different runners are not controlled speedup claims. See [STATUS.md](docs/STATUS.md) and [ROADMAP.md](ROADMAP.md).

Verified minimal uncached HTTP ping: 60,247 req/s median at concurrency 25 on one four-thread GitHub runner ([run 47242912722](https://github.com/StefanoV1989/Phrunner/actions/runs/47242912722)). This is not an application CRUD benchmark or a claim of superiority over Laravel Rust.


## Local development testing only (Linux x86_64, Ubuntu 24.04 or compatible; Windows via WSL2)

1. Open [Actions](https://github.com/StefanoV1989/Phrunner/actions), select a build whose **Validate HTTP and concurrent request isolation** and package upload steps succeeded, download artifact `phrunner-linux-x86_64`, unzip it and extract the included tar.gz.
2. In the extracted `phrunner-linux-x86_64` folder, place your PHP app in `applications/myapp/`. Its entry point must be `public/index.php`. Install its Composer dependencies normally first.
3. From that folder run:

```bash
chmod +x phrunner
./phrunner applications/demo 8080 4
# For your own app: ./phrunner applications/myapp 8080 4
```

Open http://127.0.0.1:8080/ or http://127.0.0.1:8080/ping in your browser. Postman: GET /ping, GET /version, POST /echo with JSON, GET /headers. Change PHP files and send another request, no Rust restart needed if OPcache timestamp checks pass. Ctrl+C stops the server. Optional fourth argument sets max in-flight PHP requests, e.g. `./phrunner applications/demo 8080 4 128`. The default permits at least 128 in-flight requests, bounded before body buffering; overload returns 503. Large concurrent bodies still consume memory, so tune the limit for your server.

The package links Zend Engine statically; OS libraries are still dynamic. If needed on Ubuntu 24.04, install runtime dependencies:
```bash
sudo apt install libxml2 libssl3t64 libcurl4t64 libonig5 libicu74 libpq5 libzip4t64 libgd3 libjpeg-turbo8 libfreetype6 libsodium23 libsqlite3-0 zlib1g libstdc++6
```
Check `ldd ./phrunner` and `system-libraries.txt`. The first build is experimental; availability depends on a successful CI run. No Windows-native/macOS binaries yet.

Latest experimental binary: [successful run 47316006777 — Linux artifact](https://github.com/StefanoV1989/Phrunner/actions/runs/47316006777/artifacts/15830083553). Still experimental, not production-ready. [Raw benchmark results](https://github.com/StefanoV1989/Phrunner/actions/runs/47316006777/artifacts/15832208137).

## Configure an application (CI validated)
Edit the shipped `phrunner.toml` or create a separate file outside the app:

```toml
[server]
listen = "127.0.0.1:8080"
php_threads = 4
max_inflight = 128
[application]
root = "/srv/sites/myapp"
public = "public_html"
[php]
ini = "/opt/phrunner/php.ini"
```

```bash
./phrunner --config /etc/phrunner/myapp.toml
```

The public directory must be inside (not equal to) the root, with index.php. The ini must be outside the application. Relative root/ini paths are relative to the TOML file. Run separate instances on separate loopback ports. See [deployment models](docs/DEPLOYMENT.md). Public binding and provider isolation are not ready; do not expose this experimental release even through a proxy.

## Build from source (developers only)

Ubuntu 24.04:
```bash
sudo apt install build-essential pkg-config autoconf bison re2c curl xz-utils libxml2-dev libssl-dev libcurl4-openssl-dev libonig-dev libicu-dev libpq-dev libzip-dev libjpeg-dev libpng-dev libfreetype6-dev libsodium-dev libsqlite3-dev zlib1g-dev
bash scripts/build.sh
```
Requires Rust/Cargo and internet access. PHP source release checksum pinned in scripts/build-php.sh.

## Status

First experimental milestone, not production-ready. Loopback only. One application per instance, front controller, limited static assets, buffered body/response, no TLS, native MySQL pool foundation verified in integration tests, experimental separate raw-wire proxy passed initial PDO tests, with restricted protocol and slower performance than baseline, no automatic Composer installation, no support promise for arbitrary apps/extensions. Extra trusted ABI-matched extensions can be configured in php.ini; directory loading and compatibility matrix are later stages. Do not expose to the Internet or host untrusted PHP code. MySQL first; PostgreSQL follows the initial performance experiment. No application code modifications required in the planned standard mode. See [ROADMAP.md](ROADMAP.md) and [benchmarks](benchmarks/README.md). Native bootstrap data cache and PDO bridge are deliberately deferred until baseline profiling.


## Own MySQL benchmark (experimental)
See [benchmark instructions](benchmarks/README.md) for the disposable PDO/MySQL fixture and `python3 benchmarks/mysql.py`. Direct and persistent PDO baselines do not use the Rust pool. The new experimental proxy mode is gated by real PDO protocol tests; see protocol design for limitations. PostgreSQL compatibility is planned after the MySQL experiment. See [protocol design](docs/MYSQL-PROTOCOL.md). Optional process supervision (including Workerman's own independent listener) is deferred until after core.

### Experimental native mysqlnd integration (initial CI verified)
The opt-in native mode uses mysqlnd VIO and connect_handshake hooks to route ordinary nonpersistent PDO connections to PHrunner's Rust pool inside the same process without a local proxy network socket or synthetic greeting/authentication packets. Direct authentication and lease acquisition have passed initial CI tests. Physical MySQL connections still authenticate normally at creation. Production transport/security are incomplete. No application source changes intended. See [protocol design](docs/MYSQL-PROTOCOL.md) and [status](docs/STATUS.md).


## Documentation development
[Hosting roadmap](docs/HOSTING-ROADMAP.md), [PHrunnerFile language draft](docs/REWRITE-SPEC.md) and [documentation release requirements](docs/DOCUMENTATION-ROADMAP.md) describe planned features, not current configuration support. PHrunnerFile is the proposed automatically discovered per-application routing file (no dot or extension), with Title-case directives, uppercase Apache-inspired bracket flags and conditional blocks. Tenant-editable rules are separate from administrator-controlled server/hosting configuration. Full configuration/CLI/language reference and tested deployment examples are required before stable release.
