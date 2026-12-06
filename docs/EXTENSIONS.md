# PHP extension management (design and current status)

Current PHrunner builds PHP 8.5.13 with --enable-zts --enable-embed=static and standard bundled extensions (see scripts/build-php.sh). build.rs links with --export-dynamic, and native/bridge.c starts the embedded SAPI with an explicit php.ini. The default ini documents explicit extension=/absolute/path/to/example.so and enable_dl=Off. enable_dl=Off prevents PHP code from using dl(); it does not disable startup loading of extension= or zend_extension= entries. This is an intended shared-module loading path, not proof that arbitrary modules successfully resolve all symbols or are safe with this custom multi-threaded SAPI. No general extension compatibility certification or managed installer currently exists. Do not auto-load arbitrary files dropped in an extension directory.

## Version-specific extension packages

Keep common stable modules compiled into the PHP runtime where practical. Additional PHP or Zend extensions are optional shared objects compiled against the exact runtime SDK (PHP API/Zend extension API, ZTS vs NTS, debug build flags, architecture, platform/libc, dependent libraries and symbol exports). A system PHP module or module from a different runtime cannot be assumed compatible. Ship matching PHP CLI, phpize/php-config/headers as separate developer SDK; use pinned upstream sources, reviewed build recipes, matching toolchains, CI and signed/checksummed artifacts. GitHub Releases/GHCR or the existing signed runtime catalog can distribute separate modules. Avoid compiling all extension combinations into the main executable. Source compilation is an explicit trusted administrator/developer action, never an HTTP request, tenant-triggered arbitrary build, or mandatory rebuild of SakerPHP. PIE (official PHP Installer for Extensions) / phpize are possible source-build tools, not a replacement for embedded-SAPI validation. See https://www.php.net/manual/en/install.pecl.phpize.php and https://github.com/php/pie.

Illustrative directory structure:
    /opt/saker/runtimes/<exact-runtime-artifact>/extensions/
    /opt/saker/extensions/<runtime-abi>/<extension>/<version>/
    /etc/saker/sites/<site-id>/php.ini
    /etc/saker/sites/<site-id>/conf.d/
    /var/lib/saker/sites/<site-id>/generations/<revision>/php.ini

Immutable, admin-owned binaries, manifest verifies runtime compatibility, provenance, signature/checksum, dependencies, extension names and load type. Generate effective per-site ini from enabled approved module identities, use resolved absolute paths with no writable/symlink escapes. A module can be installed once for matching sites but enabled per site, never automatically enabled across all instances. Built-in extensions cannot be unloaded using a configuration switch; allow deliberate separate builds only if required. Prevent duplicate built-in/shared modules and handle dependencies/order, zend_extension vs extension, ABI checks and incompatible module combinations. No arbitrary PHP code dl(), tenant-supplied native library or public management endpoint. CLI and SakerPanel use same role-scoped control plane.

Proposed CLI (not implemented):
    saker extension list --php 8.5
    saker extension install redis --php 8.5
    saker extension enable redis --site shop
    saker extension disable redis --site shop
    saker extension update redis --php 8.5
    saker extension remove redis --php 8.5

Activation requires fresh site generation (module startup, not request-time load/unload). Validate actual embedded SAPI, not CLI alone; verify extension_loaded, versions, startup errors, functions, dependencies, concurrency, shutdown, persistent cleanup and memory/DB pool safety. Never silently activate with missing requested extension. Old generation remains active on failure, log sanitized diagnostic. During PHP minor migration resolve compatible extension artifacts for target SDK; patch upgrades also verify exact compatibility and dependencies rather than copy old .so blindly. Preserve original config and exact prior modules for rollback, refuse remove while referenced. Only approved extension IDs and safe directives may be delegated to tenant operators, not arbitrary native code installation.

## Swoole is a special case

Swoole/OpenSwoole implement their own event loop, coroutine hooks, long-lived processes, HTTP servers and potentially thread/fork lifecycle. Swoole has ZTS builds with optional thread support, but ZTS does not certify compatibility with PHrunner's custom SAPI, native mysqlnd/libpq hooks or Tokio worker lifecycle. See https://www.php.net/manual/en/swoole.requirements.php and https://github.com/swoole/swoole-src. Loading a module and using an individual function is not proof that a coroutine server or Laravel Octane Swoole driver can safely run within embedded PHP request threads. Do not launch another HTTP listener or enable coroutine hooks/fork from ordinary embedded requests by default. For applications explicitly designed around Swoole/Workerman servers, consider separate supervised matching PHP CLI process and explicit trusted proxy route, as an optional compatibility mode with separate performance claims; not required for ordinary SakerPHP. Test Swoole separately; mark unsupported capabilities until verified.

## Implementation gate

Start with a small real shared extension (e.g. pinned phpredis or deterministic test module), build using matching SDK, confirm loaded in actual HTTP SAPI, exercise concurrent functions and repeated requests/cleanup, validate negative controls for incompatible ABI/missing modules and failed reload. Then test more real modules (APCu, Redis, Imagick, Memcached, MongoDB, Xdebug separately). Audit module symbol resolution, startup errors and custom SAPI lifecycle before advertising support. Keep current benchmark baseline unchanged and measure optional module overhead separately. No runtime code changed by this document.

## Owner clarification: cPanel-style per-site extension selection

Future SakerPanel exposes a separate PHP settings editor and extension catalog for each authorized site and selected PHP runtime. Display each module's exact version, availability, enabled/disabled state, built-in/required status, dependency requirements and compatibility warnings. Site users with explicit grants can enable/disable approved optional modules (e.g. FTP, mbstring, cURL, GD, Intl, Redis) without rebuilding SakerPHP or affecting other sites. Server administrator installs/approves native packages, defines permitted catalog and locked mandatory modules; site user cannot load arbitrary .so, modify extension paths or grant themselves privileges. Installing a shared package is distinct from enabling it for one site. If a requested module is not installed, show an authorized install/request flow; reject missing/incompatible dependencies, validate target worker generation, activate atomically and retain old generation on failure.

Important packaging change to investigate: current mbstring, cURL, GD, Intl and other modules are compiled in, so they cannot be disabled per site through php.ini. To provide actual cPanel-like toggles, build suitable optional modules as shared ZTS extensions, distribute them in the standard runtime bundle (no extra download for common modules), and enable common ones by default via generated site config. Keep Zend/core and native bridge prerequisites statically embedded (especially mysqlnd/PDO driver integration until separately proven safe with dynamic linkage); mark mandatory modules locked in UI. FTP is not explicitly enabled in current build script; verify actual module inventory, then add it as an optional package. A toggle must not pretend to disable a built-in extension or merely hide its functions. Exact module split depends on upstream build flags, inter-module dependencies, ABI and native pool interception; validate on each PHP version. Compare current fully embedded benchmark to proposed shared-module bundle with identical enabled modules and workloads; preserve performance and pooling semantics. No runtime/build changes yet. Extension selection is site-scoped and persists across patch updates; cross-minor upgrades map logical extension IDs to compatible artifacts and report missing/incompatible modules before activation.

## Administrator-supplied extension import (owner approved)

Support explicit imports of local .so files or files staged in /opt/saker/imports/ (configurable). Proposed: saker extension import ./custom.so --php 8.5, then saker extension enable custom --site shop.it. Accept imports from console or authorized local administrative panel through the same API; no automatic loading merely by copying files to ext/. Verify actual target ABI, ZTS, architecture, dependency and symbol compatibility, provenance and checksum; distinguish PHP vs Zend module and derive/validate actual module identity in a disposable isolated probe. Native module code is trusted administrator-supplied executable code: compatibility checks are not malware detection or security guarantees. Never execute untrusted modules as root or master, deny tenant arbitrary binary uploads/installation, avoid path/symlink races, copy verified bytes atomically to immutable admin-owned storage, record source and artifact digest, and validate real embedded worker startup and health before enabling. Keep package installation/import separate from per-site enablement and rollback. No implementation yet.


## Shared module readiness gate

CI #27 verified real PHP 8.4.28 and 8.5.13 live version changes, rejected candidates, rollback and restart recovery. Branch feat/php-extension-gate adds a per-revision [php] required_extensions = ["saker_test_ext"] list (lowercase ordinary module names, max 128, duplicates/invalid names rejected). Native startup checks the actual Zend module registry after PHP module startup and before any readiness acknowledgement. A missing required module is fatal even if PHP normally logs a startup warning and continues. The administrator-controlled effective php.ini still selects the absolute extension= path. This does not install modules or automatically generate/validate their full configuration; unmanaged extension entries without a required_extensions declaration are not covered by this gate. Required module presence is not a guarantee of behavior, provenance, exact extension package version or dependency integrity. Zend extensions need a separate gate. Test fixture saker_test_ext is built with each pinned SDK's phpize, verifies PHP version via a real exported function, and is loaded independently under distinct hosting UIDs. Tests exercise enable/disable via revisions, mismatched PHP ABI and missing module rejection, old-generation drain, unrelated site isolation and persisted rollback/recovery. CI pending. Native PHP extension code is executable trusted code; never import or execute tenant-supplied libraries in the master or privileged context. Full catalog, imports, signed distribution, standard shared module packaging, dependency resolution and admin panel toggles remain subsequent work.


## Approved extension catalog (implementation candidate)

The master can now declare optional PHP shared modules under each immutable runtime ID:

```toml
[runtimes.php85]
binary = "/opt/saker/runtimes/8.5.13/sakerphp"
php_version = "8.5.13"

[runtimes.php85.extensions.saker_test_ext]
path = "/opt/saker/extensions/php85/saker_test_ext.so"
version = "1.0.0"
sha256 = "<actual 64 lowercase hexadecimal characters>"
```

In the protected worker revision:
```toml
[php]
ini = "/etc/saker/sites/shop/php.ini"
extensions = ["saker_test_ext"]
```

Catalog selection requires isolated root-managed hosting with a registered runtime. A bounded ordered list selects approved module names for that exact runtime; missing/duplicate selections are errors. Master validates protected regular paths (absolute canonical paths, restricted ASCII syntax, no symlinks or writable ancestors), exact declared SHA-256 at registration and activation, with 128 MiB artifact size limit. The master never loads the library. It passes an ordered bounded manifest to the unprivileged worker through a reserved environment variable, removed before serving application code. PHP startup loads the selected modules through supplemental SAPI INI entries without editing the original PHP.ini. Native readiness verifies loaded module identity, version and dynamic loader path. Existing unmanaged administrator-controlled php.ini entries are still supported; do not duplicate a managed module there. Changes take effect through the existing immutable revision/Hot Deploy flow, with rollback and recovery. Catalog itself is loaded at master startup; adding a new catalog entry live is not yet implemented. Only ordinary PHP modules supported here, not Zend extensions; ordering is explicit rather than dependency resolution. Hashes establish consistency with trusted admin declarations, not signature/provenance or safety of native code. CI #29 tests real module fixture for both PHP versions, missing approval, bad digest, ABI and version mismatch, enable/disable, recovery and isolation. Installer/import, dynamic catalog reload, bundled common modules and panel integration remain subsequent steps.


## Live catalog revision (implementation candidate)

Optional root-only master setting, at TOML top level:
```toml
catalog_marker = "/etc/saker/catalog/current.marker"
```

The marker contains the name of a root-owned mode 0600 immutable local catalog revision TOML, e.g. catalog-0002.toml, atomically published by rename. Revision files contain only the runtimes table (same schema as the master runtime registry); entries are merged with the startup base registry. Existing identities may not be removed, replaced or remapped in a live revision. New versioned runtime IDs and additional approved module names can be added; upgrading an existing module in this first design requires a new runtime catalog ID that retains the old artifact for rollback. All selected native artifacts remain immutable, root-owned, checksum-verified, with actual worker startup identity/ABI checks. Catalog validation does not execute module code or guarantee that a new artifact will load; site activation independently checks this and retains the previous generation on failure.

Inotify plus periodic reconciliation runs only in the supervisor thread, never the HTTP request path. Invalid catalog revisions are rejected; the last accepted revision is recorded with the existing atomic protected last-good state mechanism before any dependent site deployment. On restart a committed revision is restored even if the desired marker is invalid. Publication alone does not restart or reconfigure any satellite; a separate site revision selects the desired runtime/modules. Publish the catalog first, observe acceptance, then publish site revision. Failed site revisions must be republished with a new name. Removal, artifact garbage collection, installer/import CLI, signatures and authorization API remain out of scope of this step. CI #31 checks valid additions, checksum failure, rejected identity removal/change, site PID preservation, activation, rollback and restart recovery.


## Administrator local extension import (implementation candidate)

Example (paths and hash must be actual administrator-approved values):

    sudo phrunner-master extension-import /etc/saker/saker.toml php85 redis 6.2.0 /opt/saker/imports/redis.so /opt/saker/extensions SHA256

Requires an active isolated master with a configured live catalog and a committed accepted revision. The source must already be staged in a root-owned protected directory, without symlinks; the destination directory must exist and be protected. The caller supplies an independently trusted SHA-256, module identity/version, and an existing exact runtime ID. The CLI checks architecture and ELF shared-object header, size and checksum, copies immutable content-addressed bytes without overwriting, validates the cumulative catalog and publishes an atomic revision. All administrative publishers must cooperate with the same lock; pending or rejected revisions block subsequent imports until resolved. Import is not activation and does not run native module code as root. ABI, actual name, version and path are checked by PHP and the unprivileged candidate satellite during a separate site activation. An ELF header and checksum are not proof of compatibility, signature, provenance or security. A separate disposable pre-activation probe, dependency resolution, automatic downloads/builds, package signatures, Zend extensions, garbage collection and panel API remain future work. Failed publication can leave unreferenced immutable files for later administrator cleanup. The command reports published, not accepted; check the master catalog acceptance before selecting the extension. Do not allow untrusted tenants to invoke this privileged command.

## Pre-publication compatibility probe

The local import now starts the exact embedded runtime with an empty INI and the proposed module only, under reserved UID/GID 65534, no supplementary groups, cleared environment, no-new-privileges, resource limits and a ten-second deadline. PHP checks actual loaded name, version, path and ABI before catalog publication. A failed probe leaves the accepted catalog unchanged; unreferenced content-addressed files may remain. Reserve UID/GID 65534 exclusively for unprivileged system use, not tenants. This is not a hostile-code sandbox: only trusted native modules are permitted, network/filesystem namespaces and dependency-aware probes are not implemented. Modules requiring other dynamic extensions may fail until dependency-aware installation is implemented. Site activation independently repeats identity checks.


## Dependency-aware managed modules (implementation candidate)

A catalog entry can declare `requires = ["other_module"]` for ordinary managed shared modules belonging to the same exact runtime ID. Existing entries without requires remain valid. The local administrator import command accepts optional dependency IDs after the SHA256 argument; all dependencies must already be approved for that runtime. Graph validation rejects missing, repeated, self-referential and cyclic edges. A deterministic dependency-first transitive closure deduplicates shared dependencies, and the same closure is used by the unprivileged pre-publication probe and satellite startup. All loaded managed modules must have completed startup and match the catalog version and dynamic loader path. Selecting only a dependent extension in a site revision activates its required closure; explicitly selecting the same dependency as another root does not load it twice. No new processing is added to the HTTP request path. Disabling a root does not disable a module still needed by another root.

Dependencies are trusted package metadata, not inferred automatically from arbitrary ELF or PECL sources. Built-in modules need not be declared as managed dependencies; PHP independently validates native dependencies. Automatic package download, system libraries and version-range resolution remain separate work. This graph does not yet support Zend extensions. Existing immutable runtime/module identity semantics also apply to requires. CI tests graph cycles and a real ZTS dependent fixture on PHP 8.4, missing metadata/dependency rejection, probe, per-site activation, rollback and restart recovery.


## Checksum-pinned local extension package (implementation candidate)

A package is a root-owned protected directory containing `manifest.toml` and `module.so`. Example manifest:

```toml
schema = 1
runtime_id = "php84"
php_version = "8.4.28"
module = "saker_test_dep"
version = "1.0.0"
sha256 = "<actual SHA-256 of module.so>"
requires = ["saker_test_ext"]
```

Install with `sudo phrunner-master extension-install MASTER_TOML /absolute/package/manifest.toml STORE_DIR MANIFEST_SHA256`. The expected manifest digest must be obtained independently from a trusted administrator or distributor; a digest supplied by the untrusted package itself does not authenticate it. The installer validates the bounded strict manifest, exact registered PHP version inside the existing publication lock, and module digest, then delegates to the existing native ELF validation, immutable storage, dependency closure, unprivileged compatibility probe and atomic catalog publication. Installation does not enable a module for a site; site activation and rollback are unchanged. This is offline, single-module packaging only. Signed distribution, trust-root/key lifecycle, automatic download, archive extraction, runtime package installation and automatic dependency acquisition remain unimplemented. No new HTTP request-path work. Integration tests on the new branch are pending.
