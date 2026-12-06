# PHrunnerFile — language design draft
Status: design proposal only, parser not implemented. User decision 2026-12-04 supersedes earlier uppercase and .phrunner-routes proposals. Exact filename PHrunnerFile (uppercase PH, lowercase runner, uppercase F), no leading dot or extension. Title-case directives and keywords (Rewrite, Redirect, Deny, Return, When, Not, File, Directory, And, Or); uppercase bracket flags [L,QSA]. No Apache/Nginx/Caddy drop-in compatibility claim.

## Discovery and ownership
Automatically discover PHrunnerFile in each application's private root, outside public document root, in both standalone and hosting modes. No global routing file required. Admin config determines app root, optional explicit file override, domain/UID, permitted capabilities and upstreams; tenant may edit their own PHrunnerFile without administrator intervention or server restart. An absent file on initial startup uses the safe default front controller. Never serve PHrunnerFile even if misplaced under public root or reached through rewrite or alias. Admin security policy always enforced, before and after rewrite. Tenant cannot override vhost ownership, TLS, OS identity, resource ceilings, executable policy, protected files, filesystem boundary, other sites or arbitrary upstreams. Tenant edits do not require privileged config writes. Validate files under tenant permissions with race-safe path resolution; enforce bounded file size and compile resources.

## Recommended hybrid syntax (illustrative)
Simple directives one per line, braces for condition scopes, optional nesting with explicit And/Or/Not precedence and bounded depth. No mandatory semicolon, global enclosing block, or RewriteEngine On. UTF-8, blank lines and # full-line comments. Formal tokenization and quoting to be finalized before implementation; regex/replacement spaces require quoted strings. Conditions apply only within their block. Rules evaluated in written order, with immutable admin denies independent of tenant rule order.

```apache
Deny ^/private(?:/|$)
Redirect ^/old-page$ /new-page [R=301,L]
Rewrite ^/products/([0-9]+)$ /product.php?id=$1 [L,QSA]

When Not File And Not Directory {
    Rewrite ^/.*$ /index.php [END]
}

When Method POST {
    When Path ^/api/v1/ {
        Rewrite ^/api/v1/(.*)$ /index.php?route=$1 [END,QSA]
    }
}
```

Examples illustrate proposed syntax only. Place specific conditional rules before terminal catch-all in real configurations. Product.php requires future public entrypoint policy. Conditions should inspect current normalized path, method, allowed host/query/header values, file/directory beneath authorized document root. Define scope, precedence, evaluation order, quote/escape rules, case sensitivity and diagnostics precisely. No shell or arbitrary code.

Proposed flags: L stop current pass; END terminate all routing passes; NC case-insensitive regex; QSA append original query; QSD discard original query; R=301/302/303/307/308 explicit redirect; F 403; G 410; OR condition alternative only if retained alongside explicit Or (avoid redundant/ambiguous grammar). Final semantics (including whether/how internal rewrites trigger another pass, default query handling, conflicts, capture escaping) to be specified and tested before release. Unknown flags/directives are errors. Choose documented regex dialect, bounded compilation and matching, bounded passes/nesting; Rust regex does not support lookaround/backreferences in patterns. Only authorized public PHP entrypoints may execute, never serve source. Reject unsafe targets, traversal, response splitting and unauthorized external redirects or proxy destinations.

## Hot reload
Read and compile once on startup, keep immutable per-app snapshot in RAM. Monitor parent directory (create, modify, atomic rename, delete), debounce, validate and atomically publish new snapshot for that app only. In-flight requests retain pinned old snapshot. No PHP worker or gateway restart for ordinary routing edits. User-approved availability policy: if the first PHrunnerFile is missing or invalid and there is no previously accepted snapshot, use the built-in front controller rather than returning HTTP 500 or refusing site activation. Never partially apply invalid rules. On invalid updates keep the last valid snapshot; on correction atomically activate the new valid snapshot. A deletion after successful activation must not silently remove protective rules; use an explicitly documented removal policy (a valid empty file can intentionally reset tenant routing). All administrator denies, filesystem restrictions, entrypoint policy and site isolation apply independently even during fallback. Tenant-defined denies/auth/redirects in a never-valid file are not enforced: prominently warn in diagnostics and docs. Security-critical sites may require an explicit administrator strict fail-closed policy instead of availability fallback. Admin server configuration validation remains strict. Watcher overflow reconciliation, manual admin/authorized site reload, hot reload concurrency tests, limits against tenant resource exhaustion. No per-request parsing, filesystem checks only as required by rules and access policy.

### Per-application error log
Exact proposed name PHrunnerFile.errors.log in the private application root, created on first validation/read/reload failure. Append records, never truncate on normal startup, reload or recovery. Timestamp with timezone, severity, file name, line/column where known, bounded sanitized diagnostic/error code, and action taken (default front controller or last valid snapshot). No request URLs, credentials, environment, raw sensitive source or cross-site details. Log once per failed revision rather than per request; suppress repeated watcher events and cap diagnostic sizes. Optional recovery informational record. Log writable by the isolated tenant service identity, never a privileged gateway following tenant-controlled paths; use safe directory-relative no-symlink open, regular file validation, O_APPEND, restrictive permissions and bounded resource usage. Never serve this log, even if misplaced or reached through rewrite. Exclude log from reload watch triggers; log write failure must not break valid routing and should be reported via tenant-scoped service diagnostics. Document admin-configurable size/retention and safe rotation (append within active file, do not grow forever). Tests: invalid first file, failed update, corrected update, restart, per-site isolation, log append, invalid path/symlink, unavailable log, duplicate events, deletion and admin denies surviving every fallback. No implementation yet.

## Reference documentation
Version grammar and reference every supported directive, condition, flag, variable, capture, precedence, argument, default, error, conflict and security limit. Include executable standalone/hosting examples, migration guide from common Apache/Nginx/Caddy rules, and regression tests. Do not advertise until implemented and verified.

## Shared path policy prerequisite (pending CI)
The new routing.rs normalizer will be shared by PHrunnerFile before and after rewrite. Decode percent encoding once, preserve raw REQUEST_URI, reject ambiguous separators, dot/hidden/vendor/config paths, repeated slashes and unauthorized PHP-like paths. Static opens use pinned public directory/openat2 with no symlink following. File/Directory conditions and rewritten targets must use a consistent confined policy; do not reintroduce check-then-open races or bypass admin denies. No PHrunnerFile parser implemented yet.

## Unified static/PHP integration (planned)
No explicit static mode required. Existing allowed public static files served directly; approved nested PHP entrypoints (e.g. /api/index.php) executable even without root index.php. Rewrite may select approved script and effective query; preserve original REQUEST_URI, actual SCRIPT_FILENAME/SCRIPT_NAME/PHP_SELF and documented query semantics. No PHP controller means no PHP fallback; explicit SPA index.html rewrite possible. Tenant rules cannot authorize arbitrary executable/uploaded scripts, native Rust/WASM, arbitrary upstreams or bypass admin file boundaries. See STATIC-SITES.md.

## Future SakerFile name and restart-safe diagnostics (owner reconfirmed)

Retain PHrunnerFile during development; future public name SakerFile (exact casing), and SakerFile.errors.log in the private application root after the official rebrand. Invalid syntax never turns a functioning static or PHP site into an automatic blanket 500. Retain validated last-good routing, or safe default static/front-controller if no valid revision exists; cache off during uncertain policy. Protected last-good state across restart, strict independent admin boundaries, error logging and future panel integration specified in [hosting control plane](HOSTING-CONTROL-PLANE.md). No parser implemented yet.


## SakerFile v0 compiler checkpoint (2026-12-06)

Branch feat/sakerfile-core adds a pure bounded compiler/evaluator, not live HTTP integration. Public filename SakerFile and SakerFile.errors.log are protected by shared routing normalization along with historical PHrunnerFile names. Supported initial grammar only:
```
Deny ^/private(?:/|$)
Rewrite ^/products/([0-9]+)$ /index.php?id=$1 [L,QSA]
Redirect ^/old$ /new [R=301,L]
```
Title-case directives, blank and full-line # comments, whitespace-delimited arguments, double-quoted tokens with escaped quote support. Rust regex patterns, 16 KiB file, 64 rules, 1024-byte pattern, bounded regex compilation/DFA and nesting. Deny absolute before and after rewrite regardless of order; first matching Rewrite/Redirect is terminal (L or END optional equivalent in this initial single-pass subset). NC optional; QSA/QSD mutually exclusive; explicit query replaces original unless QSA; no explicit query preserves original unless QSD. Redirect status default 302, allowed 301/302/303/307/308, local absolute path only. Numeric captures $1..$9 and literal $$; captures encoded for query, path captures revalidated by shared path policy. No shell, external redirects, proxy destinations, arbitrary PHP execution or multipass rewriting. Reject unknown directives/flags, invalid pattern or target as whole-file error. Initial diagnostics line plus bounded stable code. Conditions, Return, additional flags, watcher/atomic active snapshot, last-good persistence, diagnostic file writer, actual HTTP dispatch and PHP query/SCRIPT_NAME integration remain pending. No assertion of live support or completed CI at this checkpoint.


## Live routing checkpoint (2026-12-06)

CI #10 and #11 passed (47631258338, 47631496179), including restart-safe deployment state and bounded compiler tests. Branch feat/sakerfile-live integrates the initial single-pass grammar into actual HTTP routing and is pending CI. Discover exact SakerFile in the private application root (no admin config change), including files created after startup. Initial missing/invalid file uses default front controller and protected paths; valid empty file resets tenant rules. A worker-identity thread pins the application root, uses inotify, coalesces notifications at 250 ms and reconciles every 5 seconds. Open files relative to the pinned root with no-follow/nonblocking flags, validate bounded regular files with no existing hard links. Compile only changed content and publish immutable Arc snapshot; HTTP handlers clone under a short read lock, never read/recompile the file. Evaluate after host and original path validation; Deny returns 403, unsafe original paths remain 404, local Redirect sets validated Location; Rewrite chooses effective static/approved PHP path and query, preserving original REQUEST_URI. Existing approved entrypoint policy still applies. No changes to PHP app or master restart required for edits. Append bounded sanitized diagnostics to private SakerFile.errors.log (UTC Unix ms, stable code/line/action; 0600 new file, reject unsafe target/symlink/hardlink/nonprivate or full existing log; cap 1 MiB, emit stderr when unavailable). No rotation yet; per-revision deduplication and last-good snapshot are process-local. Deletion after successful compilation retains old rules; explicit valid empty file resets them. Remaining: durable protected last-good across worker restart (not the same as deploy marker persistence), conditions/Return and strict admin mode, column diagnostics and log rotation, richer hostile path/tenant tests and matched performance benchmark including empty policy overhead. Existing static/PHP path policy remains mandatory independent of tenant file validity. No public-production claim.


## Conditional routing checkpoint

CI #12 (47632936749) passed real HTTP routing/reload, invalid-update retention, deletion/empty reset, diagnostic symlink rejection and previous hosting gates. Branch feat/sakerfile-conditions adds the following experimental grammar, CI #13 (47634018910) pending:
```apache
When Method POST And Path ^/api/ {
    When Not Path ^/api/public/ {
        Return 403
    }
}

When Not File And Not Directory {
    Rewrite ^/.*$ /index.php [L,QSA]
}
```
Blocks open on a When line ending in a separate opening brace and close with a line containing only a closing brace. Nested scopes AND together. Not binds a single predicate, then And, then Or. No parentheses for logical grouping in this subset; regex parentheses remain valid in Path or rule patterns. Up to 4 nested scopes, 32 condition blocks and 8 predicates per block; existing 64-rule, 16 KiB and regex limits. Method is case-sensitive uppercase; Path uses bounded Rust regex over normalized path. File and Directory inspect the current normalized path beneath the pinned public root using openat2 O_PATH, no symlink resolution, no reading device/FIFO data; missing/not-a-directory is a negative predicate, other probe errors fail closed, including symlinks/special objects. Cache metadata result within the evaluation of each path only, not across requests. Evaluate predicates without short-circuit masking of probe errors. Condition checks do not authorize the subsequent file open; static/approved PHP dispatch still uses the existing security policy. Conditional Deny applies to original and explicit rewrite/redirect target regardless of order, using method and corresponding normalized path. Return supports 204/403/404/410/503 with empty body; first matching non-Deny action terminal. No filesystem I/O for policies without File/Directory. Filesystem-dependent policies run through bounded blocking admission, not Tokio I/O threads. New tests cover precedence, nested scopes, malformed grammar, existing files and directories, missing path, symlink and FIFO refusal, post-rewrite conditional deny, Return, hot reload and unchanged PID. Still pending: protected last-good SakerFile snapshot across satellite restart, strict admin mode, log rotation, cache integration, benchmark overhead including filesystem conditions, additional grammar/compatibility and public hosting audit. Do not imply Apache-compatible behavior or claim full production readiness.
