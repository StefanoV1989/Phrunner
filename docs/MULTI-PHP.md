# Multi-PHP runtime architecture (approved direction, not implemented)

PHrunner is currently built with a single statically linked PHP 8.5.13 ZTS embed SDK. scripts/build-php.sh pins that source version and checksum; build.rs uses that SDK's PHP headers and libphp.a and compiles the version-sensitive native SAPI/mysqlnd bridge. The native edge in src/edge.rs uses no Zend at runtime, but is presently shipped in the same executable. Its host map already routes to distinct backend processes. Do not claim multi-PHP exists today.

## Target packaging

Separate a PHP-independent Rust listener/router/supervisor from version-specific self-contained worker executables built against one PHP ZTS embed SDK each. Keep the Rust/C worker integration and native DB pools; no mandatory FPM, external web server or PHP source-to-Rust transpilation. Never load multiple Zend versions into the same address space: distinct exported symbols, globals, module APIs, TSRM, extension ABI, OPcache and signal/lifecycle state make this fragile. Isolate by process, site Unix identity and runtime version; pool and cache ownership scoped to site/generation. Existing same-version direct deployment remains possible. Reuse the existing native virtual-host routing architecture; the final supervisor/worker interface and performance must be tested.

Distribute signed/checksummed prebuilt runtime packages for explicitly supported PHP minor/patch + Saker/worker-protocol version + platform/architecture/libc baseline. Default installer includes one recommended supported runtime (initially validated 8.5); optionally select additional validated minors at installation or install later. No bundling all PHP versions and no mandatory compilation on production hosts. Source build remains a developer option. Build each SDK and worker against isolated prefix, cargo target/cache keys, extensions and matching headers; include dependency manifest, PHP license, exact binary checksum, build identity and SBOM. Validate compatibility with version-specific API changes in native bridge, mysqlnd and libpq. Signed manifest and pinned verification trust root; privileged installation must be explicit, no executable downloads triggered by HTTP or tenant config.

Illustrative CLI names for current codename; future branding changes phrunner to saker:

    phrunner runtime list
    phrunner runtime install 8.4
    phrunner runtime install 8.5
    phrunner runtime update 8.4
    phrunner runtime remove 8.4

These commands are proposals, not available now. Install a new runtime while existing instances keep running; choose newest validated patch of requested minor or explicit pinned release. Verify artifact integrity, extract safely to staging, then atomically register it. Keep old versions while referenced/in-flight; remove only unreferenced versions. Separate installation and activation, so an update never silently changes a running site's PHP version. No arbitrary external libphp path injection.

Example future admin-managed virtual host config (illustrative schema, not currently accepted):

    [[sites]]
    hosts = ["shop.example.test"]
    root = "/srv/shop"
    php = "8.5"

    [[sites]]
    hosts = ["legacy.example.test"]
    root = "/srv/legacy"
    php = "8.4"

Resolve PHP minor to installed exact worker artifact, record exact patch in diagnostics. Validate missing runtime as config error; never silently switch a site's PHP version. Per-site PHP ini, extension set, memory limits, worker count, Unix identity, and DB config. Tenant application file (future SakerFile) cannot install binaries or select unapproved runtimes/privileged configuration. Native CLI/Composer commands must also use matching PHP version via versioned CLI executable, not the system default. No PHP ABI-mismatched extensions.

## Activation and hot deploy

Install/update runtime in parallel with active processes; prepare fresh site worker generation on selected installed version, validate application/Composer constraints, start and health-check, atomically route new requests, drain previous generation, retain rollback. The edge remains stable. Native application source hot deployment stays independent of runtime installation. A PHP version change needs new worker process (and fresh OPcache/DB pool), not recompiling application or restarting the entire edge. Do not promise zero interruption until tested. If a failed new worker cannot serve, preserve old generation. Bound overlap in CPU/RAM and total DB connections; per-site version and worker identity included in cache namespace. No cross-version sharing of in-process PHP objects, extension state or pooled C handles. Runtime security updates should be operationally easy, but never bypass compatibility checks.

## Support policy and validation

Start with exact currently verified PHP 8.5.13 baseline, add supported minor branches after individual CI gates (8.4 and 8.6, then 8.3 according to demand/support window). Use official upstream support dates https://www.php.net/supported-versions.php and https://www.php.net/eol.php. PHP 7.4 ended upstream support 2022-11-28; PHP 8.0 and 8.1 are also EOL. PHP 8.2 upstream security support ends 2026-12-31. Do not ship EOL runtimes as normal production-safe packages; any future legacy support requires explicit opt-in, isolation and maintained security patches, and separate ABI/compatibility audit. No guarantee PHP 7 works with the current bridge. Support policy is evaluated at release, not permanently frozen to today's list.

CI build matrix per PHP minor and architecture: verify ZTS, embed ABI and extensions; run HTTP/SAPI/routing/TLS, classic/persistent lifecycle, hot deploy, native MySQL/PostgreSQL correctness gates and leak/cleanup regressions; verify version reporting, cross-site version/ini/extension isolation, installed runtime absence, signature failure, incompatible worker protocol, upgrade under load and rollback. Test two different PHP versions concurrently behind the same edge, including site-local cache/purge and DB pool isolation. Publish measured classic/persistent overhead and separate benchmarks by exact version; never compare a cached response to an actual PHP/DB execution. Existing benchmarks remain attributed to PHP 8.5.13.

Brand preparation: [approved SakerPHP identity](../branding/README.md), runtime still named PHrunner until planned rebrand before official release. This is a design document only; no runtime/installer changes in this commit.
