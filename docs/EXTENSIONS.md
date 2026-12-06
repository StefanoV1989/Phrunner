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
