# Persistent HTTP: framework-neutral contract (experimental)

Saker's PHP runtime must not recognize application framework names, import a
framework, use framework-specific reset rules, install a framework adapter,
or require the application to run a worker loop. Laravel, Symfony, Ariel,
CakePHP and ordinary PHP are compatibility targets, not runtime dependencies.

## Two calls, ordinary PHP

The existing portable interface is still the only application-facing interface:

~~~php
require __DIR__.'/../compat.php';

$warm = phrunner_run_once(static function () {
    require __DIR__.'/../vendor/autoload.php';

    // Only request-independent preparation goes here:
    // configuration, immutable route definitions, compiled catalog, etc.
    return require __DIR__.'/../bootstrap/warm.php';
});

phrunner_on_request(static function () use ($warm) {
    // Ordinary request-local processing via PHP superglobals, middleware,
    // controllers, models, echo/header/status. No explicit HTTP request
    // array or server loop. The app's existing lifecycle can be called here.
    $warm->dispatch();
}, native_http: true);
~~~

This is schematic, not a working integration for a particular framework.
The warm object in this example must not retain request-specific mutable
state. Composer autoload registration, independent bootstrapping and
immutable route definitions should remain warm if possible.

## Two distinct guarantees

* Classic Saker: normal Zend request startup/shutdown on each request.
  The code/OPcache and server-owned physical database pools can be reused;
  application instances and request state are not intentionally kept alive.
  This remains the default for arbitrary existing PHP.
* Experimental persistent native HTTP: ordinary PHP request I/O and
  server-owned scheduling, but one Zend execution context per generation.
  Reuse only deliberately request-independent state. Construct fresh mutable
  request objects/containers as needed. Application lifecycle methods can be
  used without patching the framework, but no generic engine can infer all
  mutations in arbitrary existing PHP objects, static properties, references,
  extension state or application-specific service graphs.

If a framework cannot safely retain its full application bootstrap, keep
autoload/compiled code/immutable configuration warm, and build the necessary
mutable request state in the request callback. Measure that version honestly;
do not compare a leaking warm application with a safe classic one.

The native guard now records a bounded shallow snapshot of bootstrap globals.
New/deleted/replaced globals and changed top-level scalar or copy-on-write
array values trigger a full context recycle before the next request. This is
not a deep object snapshot: mutating a nested reference, object property or
function/class static can still evade it. Existing request-resource, session,
runtime configuration and database guards are also not a proof of universal
isolation. Never advertise production compatibility on this basis alone.

## Acceptance, not adapters

The framework fixtures must remain in tests/examples, never native/ or src/.
For each framework, use the real upstream application and public lifecycle,
and compare against the classic entry point with identical behavior:

- Test request/response, identity and auth, cookies/session, middleware,
  request-scoped services, exceptions and transaction cleanup.
- Assert whether the expected bootstrap state actually stays warm.
- Test deliberate contamination and concurrent requests.
- Check deployment/reload and long-run memory behavior.
- If a naive warm-container example fails, keep the failure as evidence and
  test a safer request-local lifecycle. Do not add framework-name branches
  to the runtime to make one fixture pass.
- Publish only passing integration examples; report the amount of bootstrap
  actually retained and compare measured throughput, p95/p99, CPU and RAM.

Ariel is private: verify its integration in its own repository; do not copy
proprietary source into this public repository.

Status: design and candidate implementation, not a production-ready promise.
C1-C4 and D0 passed the native functional checkpoint on PHP 8.5.13 (run 49059910644). Laravel 13.46.0 installed and audited successfully in run 49061979362; classic passed, native full leaked state, native local rejected retained resource. The standard-object mutation guard passed the functional checkpoint 49062849561; Laravel warm no longer showed identity leakage in the six tested calls but recycled on each call. D2b candidate adds bounded two-phase restoration of simple direct scalar/plain-array properties; complex graphs and dynamic mutations still recycle. This is not universal rollback. Observed identity leaks now fail the checkpoint. Framework acceptance and full performance gate remain pending.

D2c candidate: initialized user-class static tables and references to already pinned standard bootstrap objects are now eligible for bounded two-phase restoration. No arbitrary request-object destruction, inherited/indirect static mutation, newly materialized static table, or function-static rollback is promised. Laravel native is still unvalidated; retained php://output remains a rejected resource. Checkpoint pending.

D2d candidate extends bounded restore to callback-free acyclic ordinary request-created objects and named function/method static tables (including first-use defaults and unique VM-owned reference cells). Unsafe aliases, custom handlers, destructors, cycles and weakly referenced objects remain recycle cases. Closure state, property hooks and other untracked roots are not covered. Pending validation.

D2e candidate: bootstrap closure runtime captures/statics and bounded original shared scalar reference cells are included in joint preflight. Equal identity/refcount is not general alias-graph isolation. Retained output-only stream permits a completed response but forces full generation teardown; no stream reuse. Other retained resources remain rejected. Pending checkpoint.

D2e validated in run 49066640965: all six Laravel responses pass identity checks in both native modes, but both recycle every call. D2f candidate restores supported dynamic properties and edges of already pinned cyclic/shared bootstrap object graphs; new cyclic request objects and arbitrary alias graphs remain recycle cases. JSON and PCRE scalar state restoration is targeted, not generic module-memory rollback. Pending checkpoint.

D2f validated in run 49067785411. D2g candidate adds bounded callback-free cycle traversal, conditional Zend GC and post-restore survivor verification, plus an explicit recycle fence for opaque bootstrap objects. Internal-object mutation is isolated via teardown, not in-place restoration. The generic experimental path still cannot prove full extension or alias isolation; no native Laravel acceleration claim. Pending checkpoint.
