# Per-site PHP configuration and version migration (design only)

Owner decision: preserve custom php.ini across patch upgrades and migrate compatible settings across minor upgrades without overwriting the site's original configuration. Current code already accepts [php].ini per standalone instance (outside application root), initializes Zend from that file, and disables automatic PHP_INI_SCAN_DIR discovery. The managed CLI, migration engine, layered configuration and panel roles below are not implemented.

## Layout and ownership

Example Linux installation:
- /etc/saker/saker.toml: single authoritative admin site registry and runtime assignment.
- /etc/saker/sites/<stable-site-id>/php.ini: editable per-site custom overrides, stable across runtime releases; not under web root or runtime installation directory.
- /etc/saker/sites/<stable-site-id>/conf.d/: optional explicit ordered, validated fragments; do not blindly enable environment-driven scanning. Runtime-provided default template and approved extension manifest remain separate immutable files under the exact runtime artifact directory.
- /var/lib/saker/sites/<site-id>/generations/<revision>/php.ini: effective generated configuration and migration metadata, protected, immutable per active generation. Retain previous effective config and artifact together for rollback.

Admin registry points to site-specific config; never let arbitrary tenant input select another site's path. Use stable validated IDs and safe no-symlink file operations, restrictive permissions. Admin may edit the source INI directly; CLI/panel writes use versioned validation/atomic replacement and conflict detection. User-facing php.ini must not be replaced by package updates. Explicitly document precedence: runtime safe defaults, site overrides, authorized ordered fragments, mandatory admin security/resource bounds last (enforced at effective-config generation and OS level). Preserve comments/custom settings in source. Reject ambiguous duplicate or unsupported constructs rather than silently broadening privileges. No automatic loading of arbitrary extensions, environment expansion or untrusted paths by privileged processes. Do not expose full phpinfo or secret-containing config publicly.

Proposed CLI (not implemented):
    saker php config shop --edit
    saker php config shop --validate
    saker php config shop --effective
    saker php config shop --diff
    saker site php shop 8.3 --dry-run
    saker site php shop 8.3
    saker site rollback shop

## Patch update (e.g. 8.4.x -> 8.4.y)

Install new verified runtime separately, preserve site override file and exact old generation. Generate candidate effective ini using target runtime defaults plus existing approved overrides, revalidate all values and extension ABI, including changes to upstream defaults/security behavior even in patch releases. Test actual embedded SAPI startup, not merely CLI syntax; verify effective ini values, loaded modules, limits and application health. No global restart or silent activation. On approval (or explicit opted-in update policy), atomically route to new healthy generation and drain old. If validation/health fails, retain old version/config, report failure. Warn about security risk of remaining on obsolete version. Never copy or overwrite site source INI with bundled defaults.

## Minor migration (e.g. 8.1 -> 8.3)

Build a compatibility catalog from exact target PHP/ZTS build and loaded extension directives, official migration guides and reviewed version-specific transformations. Start isolated unprivileged candidate using trusted default configuration; enumerate recognized directives (e.g. ini_get_all plus startup diagnostics, build/extension metadata), types, allowed values, mutability and dependencies. ini_get_all alone is not complete validation; unknown directives can be ignored silently by PHP. Compare explicit old overrides and effective old behavior against target baseline. Copy compatible explicit settings with same meaning (memory_limit, date.timezone, etc.); preserve intent, not entire old default template. Flag removed/deprecated/renamed directives, changed value semantics/defaults, extension availability, changed resource limits; apply only documented unambiguous mappings. Never guess a replacement or silently loosen security policy. Removed optional settings remain in archived original, omitted from candidate effective config only with explicit diagnostic/review; incompatible critical settings block migration. No copying old .so files, extension_dir or zend_extension absolute paths into a new runtime; select verified ABI-matched ZTS equivalents, fail if required extension unavailable. Example PHP 8.3 removed opcache.consistency_checks and deprecated assert.* settings (official https://www.php.net/manual/en/migration83.incompatible.php and https://www.php.net/manual/en/migration83.other-changes.php). A changed default requires reporting if it materially affects old effective behavior, not blindly freezing all historical defaults.

Produce dry-run machine-readable migration report with per-directive status unchanged/mapped/deprecated/removed/conflict/new-default, old/new values where not secret, extensions and platform checks, required actions. Validate Composer platform requirements, boot target application and representative smoke tests; this does not guarantee application compatibility. Explicit operator approval for minor change; leave existing source config untouched until reviewed migration revision is committed, retain exact old INI/runtime/config and rollback. Do not run untrusted application startup or arbitrary extension loading as master/root. If candidate invalid, keep last good routing/runtime, log sanitized diagnostic with site/revision and line/column when known. For initial invalid custom PHP ini, do not silently ignore security-sensitive settings or expose broken PHP site; report unavailable/503 for PHP when no validated safe generation exists. Static policy independent. No per-request parsing; watcher handles validation outside request path, debounce and staged activation; module-level changes need fresh process.

## Future SakerPanel hosting roles

Use explicit per-site capability grants, default deny and site scope; server administrator defines available runtimes and resource ceilings. Separate capabilities: read effective config; edit approved INI directives; choose installed approved PHP minor; request runtime installation (privileged admin approval); manage approved extensions; edit SakerFile/cache; purge cache; certificates for authorized domains; read site logs/metrics; deploy/reload/rollback; manage users/delegation. Ordinary site owner cannot install arbitrary binary/extension or alter other sites, master listeners, global security or quotas. Per-setting allowlist/range and locked policy, not unrestricted raw INI editing for delegated users. PHP INI_SYSTEM classification is not an authorization policy: many directives can alter security or execute/load code. Restrict extension, zend_extension, extension_dir, auto_prepend_file/auto_append_file, FFI and filesystem/process-affecting settings; use OS-level identity, filesystem/network/cgroup resource boundaries (PHP INI limits alone are insufficient). Memory/upload settings constrained by admin limits and Saker HTTP body/response limits. Never treat disable_functions/open_basedir as complete isolation. Keep CLI and panel on same authenticated versioned local management API, revision-based audit, least privilege and rollback. Site admin can delegate only permissions they possess and within authorized site boundaries.

Tests: patch config preservation; compatible migration; removed/deprecated/changed defaults; invalid values/syntax; required extension missing or wrong ABI; security override denial; secret redaction; per-site config isolation; failed activation/recovery, config edit race, exact rollback, version-specific CLI/Composer, resource limits, persistent callback recycle. Current 8.5.13 baseline unaffected until implementation.

Extension packaging, build SDK, approved module catalog, per-site lifecycle and Swoole-specific compatibility limits: [EXTENSIONS.md](EXTENSIONS.md). All management operations remain proposed.


## Initial offline migration planner (implementation candidate)

The master exposes `php-config-plan full|overrides OLD_DEFAULTS SITE_INI TARGET_DEFAULTS TARGET_INVENTORY NEW_CANDIDATE`. Use exact administrator-owned source and target default templates, and a newline-delimited directive inventory collected from the exact target embedded runtime using trusted defaults (for example, sorted keys of ini_get_all() in an isolated private fixture). Do not trust a tenant-supplied inventory. The command does not run PHP, fetch artifacts or activate a site.

- `full`: compare an edited legacy template to the original template; carry changed portable directives only. Comparison is lexical, not PHP semantic equivalence. A missing source directive is ambiguous and blocks planning.
- `overrides`: retain explicitly supplied portable settings even if they equal the old defaults. Target defaults fill everything else.
- A bounded restricted flat INI grammar deliberately rejects quoted/interpolated values, expressions, duplicates, inline comments and per-host/path sections. Ordinary sections are flattened. A small reviewed portable directive allowlist and basic value checks are the first gate, not a replacement for real Zend startup, admin locks or application checks. All unreviewed custom directives block planning; the explicitly reviewed removed opcache.consistency_checks directive can be omitted with a report. Unknown target baseline directives and native module loading directives block planning.
- The report is machine-readable TOML with directive names/status only, no values; a successful plan creates a new mode-0600 candidate file exclusively, never replaces source, default templates or active configuration. Blocked plans produce no candidate. Review the report and test the candidate under the target runtime before using the existing deployment pipeline. Inputs and output directory must be trusted local administrator paths.
- This first slice does not auto-discover runtime defaults, auto-generate the inventory, resolve extensions, validate every value semantically, apply admin policy, authorize delegated edits or automatically activate a migration. It is intentionally offline and adds no HTTP path overhead. Integration CI tests exact embedded PHP 8.4/8.5, changed defaults, explicit overrides, rejection, source preservation and candidate startup.


## Native inventory and portable startup defaults (candidate)

The exact PHP satellite now supports `--ini-inventory` (newline-delimited directive names) and `--ini-defaults` (restricted portable scalar startup defaults as flat INI). Run as an unprivileged account from the exact verified binary. The management-only mode starts Zend with /dev/null, disables INI scanning, ignores application configuration, never opens an HTTP listener and exits. These are built-in startup values, not a complete effective runtime configuration: the shipped Saker default template, admin locks and managed dynamic extensions remain separate. Do not substitute the portable snapshot for a full old template or discard security settings. Test both PHP 8.4/8.5; automatic catalog-driven subprocess execution, approved extension inventories, semantic validation and protected deployment integration remain open. No request path modifications.


## Public command names

Packaged runtime: `saker --ini-inventory`, `saker --ini-defaults`. The management planner is currently `saker-master php-config-plan ...`. Internal build/test paths may still use phrunner and phrunner-master; those are transitional compatibility names, not the public CLI. This does not change the existing inventory/planner semantics.


## Stable override capture and offline administrator policy (candidate)

`saker-master php-config-capture OLD_DEFAULTS EDITED_INI NEW_OVERRIDES` compares a legacy full template with its exact original baseline and writes only differing explicit assignments to a new private override file. Preserve the original files and keep this override source independent of every generated effective INI. Unknown/removed values are retained in the archive, not silently discarded; the planner still blocks or reports them. Missing original keys are ambiguous and block capture. Lexically equal explicit legacy choices cannot be inferred as intentional; use explicit overrides to record that intent. Restricted flat grammar remains unchanged.

The plan command optionally accepts `--locked-policy ADMIN_INI` (trusted administrator-owned input) after the output argument. Apply administrator assignments last, reject conflicts with explicit preserved overrides, unknown directives and native extension-loading settings; report classifications without values. This is offline composition only: actual Zend semantic validation, resource ceilings, `locked_ini` enforcement on workers, catalog identity and activation still require integration. Do not treat this as tenant authorization or arbitrary policy validation.

Output now stages a complete mode-0600 file in the trusted destination directory, syncs it, publishes via an exclusive hard link and syncs the directory. Never overwrites a destination, including symlinks. A filesystem failure after successful publication may leave a complete candidate; inspect it before retry. No active config is changed. Hard-link-capable local filesystem required. Focused PHP-free CI covers successive default changes, preserved overrides, policy conflicts, redaction, archive preservation, and no-clobber behavior. Does not rely on the native inventory/performance run currently in progress.


Inventory regression correction: OPcache and other dynamic/Zend extensions are not necessarily registered in an empty-config startup. Do not infer extension availability from the PHP minor version. Compare the native inventory to a real empty-config embedded SAPI request, check core directive/default agreement and test actual presence/absence of opcache.enable. Managed extension-aware inventories remain future integration.


## Disposable portable Zend startup check (candidate)

`saker --ini-check EXACT_PHP_VERSION < portable-overrides.ini` accepts bounded stdin and the same restricted grammar/portable value checks as the offline planner. Only reviewed portable assignments are passed to the actual embedded Zend startup; arbitrary config paths, extension loading, app execution, duplicate keys and root invocation are rejected. After startup compare actual registered INI values to requested values (canonical booleans); exit nonzero on mismatch. No listener, request worker, DB pool or live configuration change. This is a narrow registry/startup check, not comprehensive semantic enforcement, and not a validator for the entire generated INI, administrator policy or dynamic extensions. Startup warnings may appear on stderr, and a raw registered value does not prove every directive's effective behavior. Future isolated supervisor integration must check diagnostics, effective behavior, extension identities, locked policy and site smoke tests before activation. CI tests PHP 8.4/8.5, wrong version, invalid timezone, disallowed directives, size and duplicate limits. No changes to normal HTTP dispatch.
