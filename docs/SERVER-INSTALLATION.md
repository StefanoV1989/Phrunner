# Standard server installation, virtual hosts and authorization
Status: latest user decision 2026-12-04, planned. Supersedes mandatory hosting/static mode selection. Existing executable remains one application per process, loopback only. Current SAPI already forwards Bearer/Basic Authorization and parses Basic credentials; per-site switch and virtual hosts not implemented yet.

## One ordinary web server
Production Linux installation uses one PHrunner distribution and standard server service (systemd) with global listener configuration and zero or more configured virtual hosts. No mandatory --hosting flag, separate binary, application.mode or mandatory applications/ directory. One site or a hundred sites use the same configuration model. An empty server must not initialize PHP or create database pools. Keep existing positional CLI and single-instance --config usage as local development/direct trusted-app shortcuts; no additional network hop on that path. Proposed production CLI: phrunner serve (default /etc/phrunner/phrunner.toml), phrunner config test, phrunner reload, phrunner site list/status, with validated atomic reload. Existing experimental CLI remains unchanged until implementation. No implied panel integration: aaPanel/cPanel/other panels must explicitly support PHrunner via configuration adapter, or use their existing edge and a supported private upstream during migration. Avoid conflicting port ownership and panel overwrites.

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
Trusted Rust edge owns public listeners, validates Host/:authority and TLS SNI, selects exact configured domain (explicit wildcard optional), unknown/conflicting host rejected; never derive root from unsanitized Host. Per-site immutable config and compiled routing; static files served safely under appropriate OS identity or by restricted edge with equivalent authorization and confined file access. PHP requests go to per-site worker via private authenticated Unix-domain IPC (or explicitly configured private transport). Do not share Zend process or Linux UID for unrelated tenants. Avoid requiring one privileged PHP worker or a second public listener per site; systemd/supervisor manages lifecycle. Static-only site creates no Zend workers. Trusted single-app direct listener remains supported. Reverse proxy is optional per site or approved route, not a separate mandatory server mode.

Authorization forwarding to PHP default true, optional per-site [php] forward_authorization = false. Preserve single legitimate original Authorization value (Bearer opaque, Basic/Digest handled by PHP), expose HTTP_AUTHORIZATION and derived PHP_AUTH_USER/PHP_AUTH_PW/PHP_AUTH_DIGEST as applicable. Do not validate application bearer tokens on behalf of app, rewrite token contents, log values, or use headers as site credentials. Remove client-supplied proxy auth and Connection-nominated hop-by-hop headers; ambiguous duplicate Authorization or invalid value rejected, not merged or picked silently. If false omit header from all PHP-facing paths including SAPI request_info, CGI/$_SERVER, auth variables, any PHP header APIs, internal rewrite and worker IPC; remove request-local stale values between requests. If server-level authentication is added, define separate trusted policy for consuming credentials. Reverse proxy Authorization forwarding separately documented/configurable for approved upstreams, default normal end-to-end header semantics; do not forward to unrelated hosts or leak on redirects. TLS termination and trusted proxy handling must preserve legitimate auth without spoofing or logging. Existing tests cover Basic and Bearer; new tests cover disabled, reenabled per site, rewrite, duplicate/connection-nominated, concurrent isolation, HTTP/1.1 and HTTP/2 once implemented. No user .htaccess workaround required.

## Reload and performance
Ordinary source/static file replacement requires no server restart, PHP request startup/shutdown and OPcache validation remain; for multi-file releases use versioned atomic deployment and pin release; PHP ini/extension/credential/worker settings use graceful generation replacement. Site/domain additions and validated admin TOML reload publish immutable snapshots atomically; keep last-good if safe, fail closed on security revocation, existing in-flight requests finish under pinned generation. PHrunnerFile automatic hot reload and private append-only errors log retain approved rules. No recursive filesystem scan or TOML/regex parse on hot path. O(1) expected exact-host lookup, precomputed per-site metadata, bounded queues, reuse persistent authenticated local channels/connection pools if safe, no mandatory edge hop for standalone, static bypass Zend; never weaken tenant security for benchmark results. Compare direct single-app vs same-run edge/worker with equivalent CPU/RAM, workload, concurrency and TLS, measure RPS/p95/p99/CPU/RSS and mixed-sites interference; separate static and dynamic tests and test 1/many sites with per-site and aggregate limits. Do not claim identical performance or zero overhead: IPC and TLS cost must be measured, tuned without sacrificing isolation.

## Implementation sequence
After path-policy CI passes, unified static/PHP nested entrypoints and authorization option/duplicate rejection; streaming and PHrunnerFile; native MySQL multi-alias registry; standard virtual-host service/worker routing and per-site config with no mandatory hosting switch, reload, isolation, limits; reverse proxy/TLS and matched performance gates; PostgreSQL separately, packaging/systemd/Docker and security review. Current public exposure prohibited; no claim of Apache/Nginx drop-in config or production readiness.
