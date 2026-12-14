# Saker Callback adapters (experimental)

Install the local Composer package from this directory (path repository; not published yet). Enable persistent mode explicitly in Saker. Put this opt-in in the normal front controller **after Composer autoload and before the existing application boot**. On PHP-FPM, Apache, FrankenPHP or Saker classic it returns false and the original entrypoint executes. No application controller needs a request array.

Symfony (8.x candidate):

~~~php
if (\Saker\Callback\Symfony::serve(fn() => new \App\Kernel('prod', false), warm: true)) return;
// Existing Symfony Runtime/front controller remains here.
~~~

Laravel (13.x candidate):

~~~php
if (\Saker\Callback\Laravel::serve(fn() => require __DIR__.'/../bootstrap/app.php', warm: true)) return;
// Existing Laravel front controller remains here.
~~~

Use the application's actual environment/debug configuration, not literal prod if inappropriate. Default is request-local app, with Composer loaded once; warm is explicit opt-in. An optional reset callable receives the kernel/application after termination. Warm requires audited app-specific mutable state, Symfony kernel.reset services, and reset hooks for anything outside framework-managed lifetimes. Stateless buffered HTTP only in this first candidate; no native sessions/uploads, direct SAPI output, exit, streamed or binary responses, or PHP input stream. Unsupported request types reject before dispatch; unsupported response/cleanup fails closed and never replay. Classic for routes requiring unsupported behavior; do not enable globally in an unreviewed app. Candidate tests do not certify arbitrary applications. Ariel lives privately in its own experiment branch.

## Distribution decision — three independent public Composer adapters

Owner will create the dedicated Saker Server GitHub account/organization and server repository. Do not create repositories or publish packages until the owner supplies that namespace and confirms release readiness. The current combined adapters/php package is a temporary development harness, not the intended distribution. Ariel's current App/Core/SakerCallback.php implementation stays only in BaseMVC experiment/phrunner-persistent-v8 for validation; no main merge.

After adapter lifecycle, portability and competitive benchmarks pass, extract each adapter into its own public repository under the new organization. Proposed repository/package names (provisional, not registered):
- saker-server/laravel-adapter
- saker-server/symfony-adapter
- saker-server/ariel-adapter

Each repository has independent composer.json, PSR-4 namespace, explicit supported framework/PHP and Saker callback contract versions, tagged releases, changelog, license, README with composer require and minimal opt-in entrypoint, standalone unit and integration CI against supported framework versions, and compatibility tests on Saker classic, PHP-FPM and FrankenPHP. Keep the server runtime independent from all three packages. Use Composer/Packagist release workflow after namespace and licensing review. Do not publish a fourth shared package merely for convenience; choose narrowly shared portable code/versioned contract or duplication where needed to preserve independent release and install paths.

Public Ariel adapter contains only its integration glue and documented framework interfaces, no BaseMVC proprietary framework code, customer code, credentials, private Composer lockfiles or private fixtures. It must not require a nonpublic framework package through public package resolution; the consuming Ariel application already provides the compatible classes. Its full integration and performance CI stays in private BaseMVC, pinning the public adapter release/commit, with sanitized public tests for capability detection and HTTP contract. Review IP/license and public package contents before extraction. Remove the temporary in-framework adapter only after installing and validating the external package on the experiment branch. Main stays untouched until explicitly approved.

Non-Saker and disabled classic paths must continue their original framework entrypoint, without Saker-specific setup/worker state. Detect real internal registration functions, not a request header or mere environment flag. Do not compromise isolation, response correctness, or no-replay rules for distribution simplicity. Current benchmark runs 49169564362 (Laravel/Symfony) and 49169747453 (private Ariel) are still building; package split is a future release milestone, not evidence of successful adapter tests. No extra heavy CI for this documentation-only change.

## Laravel Sandbox candidate

A third opt-in lifecycle uses the upstream Laravel Octane application factory, ApplicationGateway, lifecycle events/listeners and a per-request shallow clone of the resident application. Saker keeps its own transport, buffered response checks and mandatory DB cleanup. This is not a complete Octane server implementation, nor process-level sandboxing. Require laravel/octane 2.27.0 for this candidate, register its service provider (normal package discovery or an explicit provider) and audit shared services/listeners. Do not enable Octane's own HTTP worker entrypoint on Saker.

~~~php
if (\Saker\Callback\Laravel::serve(
    fn() => require __DIR__.'/../bootstrap/app.php',
    sandbox: true
)) return;
// Original Laravel entrypoint.
~~~

Local and Warm remain unchanged (shared DB cleanup refactored without changing its behavior). Sandbox is separate and experimental. No automatically safe arbitrary singletons or static properties, sessions, uploads, streaming, direct output, task APIs, or full Octane server feature compatibility. Benchmark only after verified isolation and genuine bootstrap reuse. Symfony and private Ariel sandbox variants are later candidates; shallow cloning a Symfony kernel or Ariel static router is not sufficient for safe sharing.

### Laravel generated manifests and deployment generations

Prepare package discovery and the provider manifest for the exact application configuration before starting persistent workers. Laravel can rewrite `bootstrap/cache/packages.php` and `bootstrap/cache/services.php` during cold bootstrap or after provider changes; these are executable deployment metadata and must not be broadly excluded from Saker's code watcher. Use a staged release with generated manifests prepared before activation, or framework-supported APP_PACKAGES_CACHE and APP_SERVICES_CACHE paths in a private per-release directory; replace the generation on provider/config/dependency changes. The comparative fixture now prebuilds these two files per arm in a separate disposable directory and mounts that directory read-only for both Saker and Franken/FPM; no production watcher bypass or arbitrary app cache reuse. The initial 503 was a generation fence; the manifest rewrite is a source-supported suspected trigger, not proven by the original logs (which contain no changed-path attribution). A repeated clean run is required.

## Symfony fresh-container sandbox candidate (8.2)

`Symfony::serve($factory, sandbox: true)` retains only an unbooted kernel prototype. Symfony's clone lifecycle clears the boot/container state; each clone has a fresh request container and is shut down after termination. The prototype must never handle requests. Custom kernel properties, clone hooks, bundles, static state and external side effects must be audited; no universal isolation guarantee. Loaded code and compiled container metadata remain reusable. The new fixture checks an intentionally untagged mutable service, kernel identity, route data and boot/autoload markers. Acceptance and performance vs Local/Warm remain pending CI.
