# Quick start and architecture

[Manual index](README.md)

## Install and run locally

Linux x86_64 (Ubuntu 24.04 used by CI); native package contains the embedded ZTS PHP binary, separate PHP-free master, launcher, demo and documentation. Verify the archive against the published checksum, then extract and start the included demo:

```sh
sha256sum -c phrunner-linux-x86_64.tar.gz.sha256
tar -xzf phrunner-linux-x86_64.tar.gz
cd phrunner-linux-x86_64
./sakerphp run --config phrunner.toml
curl http://127.0.0.1:8080/ping
```

Use a fully successful build artifact. See [deployment](../DEPLOYMENT.md) for system libraries/build prerequisites; check ldd and system-libraries.txt. Composer/CLI must use a separately suitable matching PHP CLI; the embedded HTTP runtime is not a general-purpose replacement for the PHP command. Run standalone as an unprivileged user. Full installer, signed distribution, Docker and final production validation are still roadmap work.

## Application layout

```text
/srv/sites/shop/
  SakerFile
  vendor/
  src/
  public/
    index.php
    assets/
    api/index.php
/etc/sakerphp/shop.toml
/etc/sakerphp/shop.ini
```

Example worker TOML:

```toml
[server]
listen = "127.0.0.1:8080"
php_threads = 4
max_inflight = 128
hosts = ["localhost"]

[application]
root = "/srv/sites/shop"
public = "public"

[php]
ini = "/etc/sakerphp/shop.ini"
entrypoints = ["/index.php", "/api/index.php"]
```

Both scripts must exist. Check and run:

```sh
sakerphp config check /etc/sakerphp/shop.toml
sakerphp run --config /etc/sakerphp/shop.toml
curl -H 'Host: localhost' http://127.0.0.1:8080/
```

For a conventional single-entrypoint PHP application omit the nested entrypoint. For a pure static site set `entrypoints = []`, no PHP initialization or INI needed. Put index.html and assets under public. Public must be a strict child directory of application root; private code/config must stay outside it. Static MIME allowlist and confined opens are enforced; arbitrary uploaded PHP is never executable merely because of its extension. [SakerFile](sakerfile.md) explains rewrites and SPA fallback.

## Serving models

- `sakerphp run`: direct loopback HTTP(S), Zend in the Rust process; classic PHP request lifecycle by default, no FPM or external reverse proxy.
- `sakerphp host --config MASTER_TOML`: native supervisor routes original accepted TCP descriptors to site satellites; each isolated site has separate UID/GID, PHP pool and resource cgroup. Public HTTPS/HTTP requires explicit protected catalog and hot-deploy setup. Dual transport shares a satellite per site. No generic proxy hop.
- `sakerphp serve --config EDGE_TOML`: older loopback-only buffered HTTP edge, separate upstream processes; limited protocol support, not the planned general reverse proxy.

See [configuration](configuration.md) for the three different schemas. Do not interchange them.

## Deploy and rollback

Classic source files can be replaced atomically with OPcache revalidation configured appropriately; this alone does not guarantee atomic multi-file releases. Persistent application code needs a generation/process replacement because PHP definitions and objects may survive requests. Managed supervisor deploy uses protected immutable revision TOMLs and a root-private marker containing the revision basename (e.g. site-v2.toml). Keep older config, runtime, ini and certificate files for rollback. Supervisor validates a new generation and waits for readiness, commits last-good then swaps the site route slot. Other sites remain separate. Prior generation drains within a bounded retirement deadline (10 seconds); long-lived connections are not guaranteed to survive. A rejected candidate leaves the accepted revision serving. Restore the marker to the accepted revision before another administrative publication; never mutate a rejected/accepted immutable revision in place. Use config stage/approve for managed PHP migration and tls rotate/reconcile for certs. See [CLI](cli.md), [HOT-DEPLOY](../HOT-DEPLOY.md). Global master config changes may require a master restart; the live catalog and site revision markers have their own watchers.

## Not yet a production deployment

Do not expose a development candidate to untrusted tenants or public Internet traffic before final ingress/security audit. Generic public reverse proxy, load balancing, HTTP/3, Gzip/Brotli, broad static HTTP semantics, process manager, complete installer and panel are planned, not enabled by these examples. Fixed-original paired benchmarks remain separate from the final release benchmark.
