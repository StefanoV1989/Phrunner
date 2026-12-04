# PHrunner

Experimental PHP application server written in Rust + Tokio, with embedded PHP 8.5 ZTS. No PHP-FPM, no external PHP process. PHP is reinitialized per request. App and Composer dependencies stay on disk.

## Try it (Linux x86_64, Ubuntu 24.04 or compatible; Windows via WSL2)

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

Verified experimental binary: [successful run 47151194545 — Linux artifact](https://github.com/StefanoV1989/Phrunner/actions/runs/47151194545/artifacts/15749066276). Uncached minimal ping: 26,297 req/s median at 25 concurrent connections, four PHP threads. See [status](docs/STATUS.md) for scope and limitations.

## Build from source (developers only)

Ubuntu 24.04:
```bash
sudo apt install build-essential pkg-config autoconf bison re2c curl xz-utils libxml2-dev libssl-dev libcurl4-openssl-dev libonig-dev libicu-dev libpq-dev libzip-dev libjpeg-dev libpng-dev libfreetype6-dev libsodium-dev libsqlite3-dev zlib1g-dev
bash scripts/build.sh
```
Requires Rust/Cargo and internet access. PHP source release checksum pinned in scripts/build-php.sh.

## Status

First experimental milestone, not production-ready. Loopback only. One application per instance, front controller, limited static assets, buffered body/response, no TLS, native MySQL pool foundation under CI validation (not yet wired to PHP or exposed as a proxy), no automatic Composer installation, no support promise for arbitrary apps/extensions. Extra trusted ABI-matched extensions can be configured in php.ini; directory loading and compatibility matrix are later stages. Do not expose to the Internet or host untrusted PHP code. MySQL is the only database pooling target in the current scope. No application code modifications required in the planned standard mode. See [ROADMAP.md](ROADMAP.md) and [benchmarks](benchmarks/README.md). Native bootstrap data cache and PDO bridge are deliberately deferred until baseline profiling.


## Own MySQL benchmark (experimental)
See [benchmark instructions](benchmarks/README.md) for the disposable PDO/MySQL fixture and `python3 benchmarks/mysql.py`. The initial direct baseline does not use the Rust pool yet. PostgreSQL compatibility is planned after the MySQL experiment. See [protocol design](docs/MYSQL-PROTOCOL.md). Optional process supervision (including Workerman's own independent listener) is deferred until after core.
