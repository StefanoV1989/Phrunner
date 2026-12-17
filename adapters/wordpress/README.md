# Tensekai WordPress adapter — experimental, not for public production

The server is framework-agnostic. All WordPress knowledge stays in this independent adapter and its laboratory fixtures. No modifications to WordPress core, no forced replacement of `index.php`, no overriding `db.php`, `object-cache.php` or `advanced-cache.php`.

## WordPress admin stays Classic

`/wp-admin/` and its admin endpoints, including `admin-ajax.php` and `admin-post.php`, are intentionally outside this adapter's ISEKAI scope. Route them through Classic from the start, even on a site that enables ISEKAI for eligible public frontend requests. Core, theme and plugin administration stays on the normal WordPress path. This is a supported split, not an unfinished admin feature. The routing decision is made before dispatch, with no re-execution after attempting ISEKAI.

This decision does not rule out qualifying authenticated frontend or API requests later. Those would require separate compatibility and isolation evidence; they are not part of the first anonymous-frontend gate.

## Deployment design

Classic remains the default for all installations until explicit qualification. The eventual integration uses a private, operator-selected bootstrap entrypoint and generic server generation/admission interface, not a WordPress-specific server implementation. For normal PHP servers WordPress runs its original front controller unmodified. The optional MU plugin is a lifecycle notification bridge only: it never switches modes, runs the engine, trusts a request header or grants access to an administrative action.

Prepare an immutable staged installation, then run `php adapters/wordpress/prepare.php /absolute/path/to/staged/wordpress` offline. Keep the returned manifest private, outside the document root. The digest covers the conventional core/config/plugin/theme/language/drop-in code layout; uploads are not hashed as executable release code. Disallow unreviewed external/symlinked paths, custom content locations and writable executable trees for resident deployments. Generation hashing alone does not cover database options, active plugins, external dependencies or data mutations. The deployment coordinator must stop ISEKAI admission and drain existing requests before core/plugin/theme/config or activation changes, create and verify a new generation, and only activate it after compatibility gates. The optional MU plugin emits `tensekai_wordpress_generation_invalidated` on lifecycle events, not a pre-mutation fence. In-place automatic updates remain Classic until the generic coordinator is integrated and proven. No request is executed twice or replayed after side effects.

## Resident lifecycle experiment

`src/ResidentLifecycle.php` is deliberately limited to explicitly selected experiments. Boot stock `wp-load.php` at global scope, close the stock nonpersistent mysqli connection and clear the default in-memory cache before sealing. Each request gets a new connection; rollback any unfinished transaction and close it before the memory image is restored. Fail closed on errors; no pooled/live mysqli handle in the snapshot. Do not infer that this certifies all PHP extensions or arbitrary plugin-owned resources. External object cache, database drop-ins, multisite, PHP sessions and persistent DB hosts are refused.

The first CI uses real WordPress 7.2 with MySQL, real posts, actual signed-cookie identities and native WordPress capability checks. It alternates admin, subscriber and anonymous users, mutates static/global/hook/cache state and a DB transaction, checks reset across owners/epochs, and verifies real query output. Only after these gates pass may it compare the same query workload on resident versus disposable fresh bootstrap. This is a diagnostic **not a full HTTP WordPress benchmark**; it does not test the complete front controller, themes, plugins or HTTP exit/header handling.

## Remaining work before an adapter is eligible

- Preserve actual WordPress global-scope include, request superglobal/SAPI input, headers/cookies/status/output, exit/bailout and shutdown semantics, and all per-request lifecycle hooks. Full neutral `wp-load.php` boot may capture `init`, `wp_loaded`, user- or option-dependent behavior. Do not promote it without semantic equivalence. Investigate a code-only/early neutral boundary if full boot is not reusable; never edit core or skip mandatory hooks to get a benchmark score.
- Compare real front-page, post, search, REST and 404 with stock Classic using the same theme/database and plugins; test auth/nonces, direct scripts, cron, uploads, sessions, writes, external resources, exact-once effects, long-run and update/deploy generations. Verify that admin and admin AJAX remain Classic, not candidates for ISEKAI. Route unsupported requests to original Classic **before** dispatch (or refuse unsupported sites), not after an attempted ISEKAI request. No public production routes are enabled by this tranche.
- Certify supported exact PHP/WP/plugin/theme combinations; separately test broader versions, persistent DB pool semantics, update invalidation and security. Full release benchmark comes after production integration and security hardening.

The experimental gateway and fixtures stay independent of the eventual production adapter API. No framework-specific changes to Rust or C in this tranche.

## Managed-integration starting point

The [early WordPress lifecycle experiment](https://github.com/StefanoV1989/Phrunner/actions/runs/49917688876) already passed five stock front-end comparisons and an external exactly-once shutdown audit for the scoped anonymous GET fixture, under tracked verified reset with JIT tracing and with JIT off. It preloads adapter definitions only; the stock WordPress front controller and request-dependent bootstrap still run with the real request. This is an experimental, independently built gateway, not a grant to use the adapter in the managed owner. Do not conflate it with the neutral literal-plan fixture.

The [early benchmark](https://github.com/StefanoV1989/Phrunner/actions/runs/49919108630) used a fresh-bootstrap control, not PHP-FPM or FrankenPHP. At C64, reported median RPS was 136.15 fresh versus 131.78 early; p99 was 874.69 ms fresh versus 990.21 ms early. Those are arm medians, not medians of paired ratios. Do not make the early route a default or a performance claim from this screen. The existing [Classic HTTP identity baseline](https://github.com/StefanoV1989/Phrunner/actions/runs/49983978690) supplies additional cases to retain as Classic fallback, not as eligible early routes.

The next managed gate must use a reviewed built-in adapter profile tied to an approved immutable release and exact runtime, not accept executable bootstrap text from Madosho or a literal data frame. It must perform the same early semantic comparison within the managed launch contract. No core modifications, bootstrap execution merely for discovery, per-request filesystem checks, or replay after an attempted dispatch. Unsupported WordPress features keep Classic. Repeat the matched functional and performance comparison before considering activation.
