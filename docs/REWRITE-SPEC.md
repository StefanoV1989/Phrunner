# PHrunner Routes — language design draft
Status: specification proposal only, parser not implemented. Approved direction: uppercase directives, Apache-style square bracket flags, compact syntax, separate per-app file. Do not advertise Apache/Nginx drop-in compatibility.

File: .phrunner-routes at application root outside document root; configured by admin per site. UTF-8, newline-delimited, blank lines and # full-line comments. No RewriteEngine On. Define quoted strings/escaping and precise tokenization before coding; regex spaces use quoted values. Rules are evaluated in written order, consecutive WHEN clauses bind to next action and are AND by default. [OR] on a condition joins an alternative group; grouping precedence must be explicitly documented and tested.

Illustrative draft:
```apache
DENY ^/private(?:/|$)
REDIRECT ^/old-page$ /new-page [R=301,L]
REWRITE ^/products/([0-9]+)$ /product.php?id=$1 [L,QSA]
WHEN NOT FILE
WHEN NOT DIRECTORY
REWRITE ^/.*$ /index.php [L]
```

Proposed flags: L stop current pass; END terminate all routing passes; NC case-insensitive regex; QSA append original query; QSD discard original query; R=301/302/303/307/308 explicit redirect; F 403; G 410; OR condition alternative. Final semantics (including whether/how internal rewrites trigger another pass, default query handling, conflicts, capture escaping) to be specified and tested before release. No claim of exact Apache behavior. Unknown flags/directives are errors, not ignored. Existing safe front controller works without any route file. Only explicitly permitted public PHP entrypoints may execute; example product.php requires future entrypoint policy. Denies and admin security boundary cannot be bypassed by rewrites. Regex dialect must be chosen and documented (Rust regex lacks lookaround/backreferences in patterns; numbered captures in replacements are possible). Bounded source size, regex compilation limits, pass limits and safe URL/path validation. No route-driven execution outside allowed public root, privilege changes, arbitrary proxy destinations or external redirects unless explicitly permitted by policy. Reject response splitting and traversal. Conditions may inspect method, host, path, query, headers and real file/dir under authorized root; no shell or arbitrary code.

Parse and compile once at startup, keep immutable per-site snapshot, watch parent directory for create/rename/delete/replace, debounce and validate. Atomic swap, existing requests pin old snapshot. Invalid update log file/line and retain last valid config unless security policy requires fail-closed; invalid initial config fail startup. Define deletion policy explicitly (do not silently drop deny rules). Add reload CLI and tests for event loss and concurrent deploy. No per-request rule parsing. File existence checks remain when rules require them. Version language before stable release.

Reference docs must list each supported directive, arguments, flags, variables, defaults, precedence, invalid combinations, security constraints and examples, plus migration guide and tested fixtures. Only mark implemented once tests pass.
