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
