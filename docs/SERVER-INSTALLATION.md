# Standard server installation, virtual hosts and authorization
Status: latest user decision 2026-12-04, planned. Supersedes mandatory hosting/static mode selection. Existing executable remains one application per process, loopback only. Current SAPI already forwards Bearer/Basic Authorization and parses Basic credentials; per-site switch and virtual hosts not implemented yet.

## One ordinary web server
Production Linux installation uses one PHrunner distribution and standard server service (systemd) with global listener configuration and zero or more configured virtual hosts. No mandatory --hosting flag, separate binary, application.mode or mandatory applications/ directory. One site or a hundred sites use the same configuration model. An empty server must not initialize PHP or create database pools. Retain existing positional CLI and single-instance --config only as transitional internal development/benchmark tools until the standard vhost configuration covers all use cases; do not advertise a separate standalone runtime deployment mode. Production, local development and Docker all use the same standard virtual-host configuration, even for one site. A single config may define a one-site server without requiring separate sites.d files. Do not require an extra IPC hop solely because vhosts are configured: investigate safe direct fast paths for single trusted sites under the correct OS identity and equivalent policy; preserve isolation for unrelated tenants. Proposed production CLI: phrunner serve (default /etc/phrunner/phrunner.toml), phrunner config test, phrunner reload, phrunner site list/status, with validated atomic reload. Existing experimental CLI remains unchanged until implementation. No implied panel integration: aaPanel/cPanel/other panels must explicitly support PHrunner via configuration adapter, or use their existing edge and a supported private upstream during migration. Avoid conflicting port ownership and panel overwrites.

## Proposed installed layout and configuration
Illustrative only, syntax pending implementation. Native package binary in /usr/local/bin or distro package path, administrator-owned /etc/phrunner/phrunner.toml and /etc/phrunner/sites.d/*.toml, logs under /var/log/phrunner or journal, private runtime sockets under /run/phrunner. Application code may be anywhere allowed by administrator and OS permissions (/var/www, /srv/www, /home/user, existing public_html layout). Not forced under binary installation or an applications folder; applications/ in the repository is a development convention. Keep root private and public directory strictly inside it; admin-owned config/ini outside tenant-writeable tree. Example global:
```toml
[server]
listen = ["0.0.0.0:80", "[::]:80"]
sites = "sites.d/*.toml"
```
IPv6 wildcard interaction must be handled explicitly (e.g. IPV6_V6ONLY); examples not usable in current loopback-only runtime. HTTPS listener, cert/SNI/ACME policy separate, security gates first.
Example /etc/phrunner/sites.d/gestionale.toml:
```toml
[site]
domains = ["gestionale.example.it", "www.gestionale.example.it"]
user = "gestionale"

[application]
root = "/var/www/gestionale"
public = "public_html"

[php]
entrypoints = ["/api/index.php"]
forward_authorization = true
threads = 8

[databases.database1]
driver = "mysql"
host = "127.0.0.1"
port = 3306
database = "gestionale"
username = "gestionale"
password_env = "DB_PASSWORD"
pool_size = 8
```
Site ID derives from admin-defined unique stable identifier (e.g. file stem), not arbitrary HTTP Host. An independent api.example.it or blog.example.it has its own site config, root/UID/process/pool; multiple domains for same site share that site's worker. Site without PHP entrypoints need not initialize PHP or DB, static and PHP may coexist with no mode switch. Static routes bypass PHP request lifecycle. Multiple sites may intentionally connect to the same DB server/database/account if administrator authorizes it, but no implicit physical pool sharing across site/security boundaries; prefer separate least-privilege accounts. Aggregate caps across sites and worker generations; no database stanza needed for DB-free site. DB secret references scoped to that site's worker only. See DATABASE-REGISTRY.md. PHrunnerFile remains application-level rewrite/redirect/deny config; cannot alter domain, UID, DB, authorization forwarding policy or execution allowlist.

## Routing, Authorization and isolation
Trusted Rust edge owns public listeners, validates Host/:authority and TLS SNI, selects exact configured domain (explicit wildcard optional), unknown/conflicting host rejected; never derive root from unsanitized Host. Per-site immutable config and compiled routing; static files served safely under appropriate OS identity or by restricted edge with equivalent authorization and confined file access. PHP requests go to per-site worker via private authenticated Unix-domain IPC (or explicitly configured private transport). Do not share Zend process or Linux UID for unrelated tenants. Avoid requiring one privileged PHP worker or a second public listener per site; systemd/supervisor manages lifecycle. Static-only site creates no Zend workers. Existing single-app direct listener remains a transitional internal benchmark/development path; no separate public product mode. Reverse proxy is optional per site or approved route, not a separate mandatory server mode.

Authorization forwarding to PHP default true, optional per-site [php] forward_authorization = false. Preserve single legitimate original Authorization value (Bearer opaque, Basic/Digest handled by PHP), expose HTTP_AUTHORIZATION and derived PHP_AUTH_USER/PHP_AUTH_PW/PHP_AUTH_DIGEST as applicable. Do not validate application bearer tokens on behalf of app, rewrite token contents, log values, or use headers as site credentials. Remove client-supplied proxy auth and Connection-nominated hop-by-hop headers; ambiguous duplicate Authorization or invalid value rejected, not merged or picked silently. If false omit header from all PHP-facing paths including SAPI request_info, CGI/$_SERVER, auth variables, any PHP header APIs, internal rewrite and worker IPC; remove request-local stale values between requests. If server-level authentication is added, define separate trusted policy for consuming credentials. Reverse proxy Authorization forwarding separately documented/configurable for approved upstreams, default normal end-to-end header semantics; do not forward to unrelated hosts or leak on redirects. TLS termination and trusted proxy handling must preserve legitimate auth without spoofing or logging. Existing tests cover Basic and Bearer; new tests cover disabled, reenabled per site, rewrite, duplicate/connection-nominated, concurrent isolation, HTTP/1.1 and HTTP/2 once implemented. No user .htaccess workaround required.

## Reload and performance
Ordinary source/static file replacement requires no server restart, PHP request startup/shutdown and OPcache validation remain; for multi-file releases use versioned atomic deployment and pin release; PHP ini/extension/credential/worker settings use graceful generation replacement. Site/domain additions and validated admin TOML reload publish immutable snapshots atomically; keep last-good if safe, fail closed on security revocation, existing in-flight requests finish under pinned generation. PHrunnerFile automatic hot reload and private append-only errors log retain approved rules. No recursive filesystem scan or TOML/regex parse on hot path. O(1) expected exact-host lookup, precomputed per-site metadata, bounded queues, reuse persistent authenticated local channels/connection pools if safe, no unnecessary IPC hop for a safely isolated one-site configuration, static bypass Zend; never weaken tenant security for benchmark results. Compare direct single-app vs same-run edge/worker with equivalent CPU/RAM, workload, concurrency and TLS, measure RPS/p95/p99/CPU/RSS and mixed-sites interference; separate static and dynamic tests and test 1/many sites with per-site and aggregate limits. Do not claim identical performance or zero overhead: IPC and TLS cost must be measured, tuned without sacrificing isolation.

## Implementation sequence
After path-policy CI passes, unified static/PHP nested entrypoints and authorization option/duplicate rejection; streaming and PHrunnerFile; native MySQL multi-alias registry; standard virtual-host service/worker routing and per-site config with no mandatory hosting switch, reload, isolation, limits; reverse proxy/TLS and matched performance gates; PostgreSQL separately, packaging/systemd/Docker and security review. Current public exposure prohibited; no claim of Apache/Nginx drop-in config or production readiness.

## Coexistence and migration topologies (latest clarification)
One standard virtual-host server configuration in all deployments; listener addresses/ports and per-site routing determine role, not a hosting/standalone switch. (1) Existing panel stack: Nginx owns public :80/:443, forwards selected domains to PHrunner private 127.0.0.1:8081, others continue to Apache/FPM. Multiple PHrunner vhosts can share one private listener; preserve Host and original URI/query, default Authorization forwarding, trusted proxy-derived scheme/client IP only from configured peers, do not expose backend publicly. Edge directly facing Internet should overwrite X-Forwarded-For with remote_addr (or carefully construct validated chain with trusted upstreams); never trust arbitrary inbound forwarding headers. TLS at Nginx or explicit backend TLS. SSE/WebSocket/streaming buffering/timeouts require dedicated verified configuration. Use panel-supported per-domain configuration/templates and verify no overwrite; no automatic aaPanel/cPanel compatibility. (2) Clean host: PHrunner owns public :80/:443 after TLS/security gates, handles vhosts/static/PHP/approved reverse proxy. (3) Dedicated address: PHrunner may own :80/:443 on separate IP only when other listeners do not overlap (including wildcards/IPv6); DNS A/AAAA must point correctly; no hostname-based socket sharing. (4) Docker or local one-app: same vhost config and mounted arbitrary root, listener/port appropriate to container/local network; no mandatory applications subfolder. Keep current direct CLI for internal regression and benchmark comparisons while migrating existing tests, not a second official deployment interface. Do not delete it prematurely or force unsafe multi-tenant optimization. Test migration behind Nginx (Host, TLS scheme, client IP, Authorization, request bodies, streaming and unknown-host rejection), clean-host routing, distinct listeners, local one-site and Compose on same config schema. Measure direct-vs-vhost and proxy path RPS/p95/p99/CPU/RSS with matched resources; no promise of zero overhead. Current path gate 47328879961 completed successfully; subsequent docs commits do not change tested code. All deployment extensions remain planned.


## Approved Linux filesystem layout — SakerPHP

For fresh managed hosting installations, default to /var/www/<site-id>/www as public document root and /var/www/<site-id> as private application root. This is the default provisioning convention, not a mandatory migration of existing applications. Do not add a redundant htdocs layer. The site ID is stable, admin-validated and independent of domain aliases; never interpolate an arbitrary HTTP Host into a filesystem path. Allow explicit application root and public subdirectory overrides, including Laravel's public, existing public_html and mounted container paths. Existing runtime default public remains unchanged until installer and migration gates pass. Private application code/config outside www must never be served by HTTP. Installer and site provisioning must not overwrite existing directories or change permissions recursively without approval.

```text
/var/www/
  example-site/
    www/                     # only document root exposed
      index.php
      assets/
    app/                     # example private code
    vendor/
    storage/
    .env
    SakerFile                # private routing/cache rules
  another-site/
    www/
/etc/saker/
  saker.toml                 # administrator-controlled master
  sites.d/
    example-site.toml        # host aliases, identity, root, limits
  sites/
    example-site/
      php.ini                # controlled per-site overrides
  certs/
    example-site/            # protected chain and key
/opt/saker/runtimes/         # immutable versioned workers and PHP CLI
/var/lib/saker/              # protected runtime state, ACME, generations
/var/log/saker/              # scoped service/site logs
/run/saker/                  # private administrative IPC
```

Example existing worker config syntax (validated loopback feature):
```toml
[application]
root = "/var/www/example-site"
public = "www"
```

The managed installer will create sites with distinct UID/GID and least privilege, root-controlled configuration separate from tenant-writable code, no cross-site permissions, explicit public root and confined path opening. Code ownership/deploy write privileges and writable storage are separate; prefer immutable releases for safe hot deploy. Do not expose dotfiles/secrets or permit symlink escape; real OS-level access and PHP script/include policies still need validation for hostile tenants. PHP frameworks need correct document root, not moving all private files into www. Domain/IP bindings are administrator-controlled and checked against site routing, never direct path lookup. Multi-IP/public listeners and alias support must pass dedicated gates. An IP-only TLS site needs explicit certificate and routing policy, not an insecure default tenant for missing SNI.

Fresh install, create site, configure, start, stop, scoped restart, reload, remove (explicit non-destructive defaults), backup and rollback must work headless without SakerPanel. Do not claim the proposed installer, commands, public listener or provisioning exists yet. The current runtime already accepts a strict configurable public subdirectory, including www, and explicit private application root.
