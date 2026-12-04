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
Read and compile once on startup, keep immutable per-app snapshot in RAM. Monitor parent directory (create, modify, atomic rename, delete), debounce, validate and atomically publish new snapshot for that app only. In-flight requests retain pinned old snapshot. No PHP worker or gateway restart for ordinary routing edits. Invalid edits log app/file/line, expose tenant-scoped status, retain last valid snapshot unless security revocation requires fail closed. File deletion after successful activation must not silently remove protective rules; require explicit validated removal policy. Invalid initial file fails site activation, not unrelated sites. Watcher overflow reconciliation, manual admin/authorized site reload, hot reload concurrency tests, limits against tenant resource exhaustion. No per-request parsing, filesystem checks only as required by rules and access policy.

## Reference documentation
Version grammar and reference every supported directive, condition, flag, variable, capture, precedence, argument, default, error, conflict and security limit. Include executable standalone/hosting examples, migration guide from common Apache/Nginx/Caddy rules, and regression tests. Do not advertise until implemented and verified.
