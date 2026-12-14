# Persistent HTTP: framework-neutral contract (experimental)

Saker's PHP runtime must not recognize application framework names, import a
framework, use framework-specific reset rules, install a framework adapter,
or require the application to run a worker loop. Laravel, Symfony, Ariel,
CakePHP and ordinary PHP are compatibility targets, not runtime dependencies.

## Owner-approved isolation-first policy (2026-12-13)

Saker Server is universal by preserving ordinary PHP execution as the compatibility reference, not by claiming that every possible application can safely reuse every PHP object. Native server, OPCache/JIT and physical DB pools remain independent of the logical PHP request. Ordinary PHP (including legacy multi-file/multi-entrypoint applications) uses full Zend startup/shutdown by default, no required framework, adapter or application edits. Optional run_once/on_request warm mode is experimental and must retain only demonstrably reusable state. If any state cannot be safely restored, execute the necessary code afresh on each request; discard unsafe contexts before the next request. Preserve a completed valid response only when cleanup is safe; never replay a request after dispatch or an uncertain external side effect. Do not switch an already executing request to classic and execute it twice. No framework-name heuristics, no mandatory adapters and no raw module-memory copying. Opaque extension state, request-global side effects and untracked roots are reasons to prefer classic, not reasons to weaken guards. Symfony/Ariel may be easier but must independently pass tests; CakePHP and unmodified legacy PHP are also targets. Universal zero-leak or universal acceleration is not established by fixture success.

Release acceptance: compare stock PHP/FPM semantics and classic Saker against every optimized fixture; distinguish true reuse from per-request recycle. Test multi-entrypoint legacy PHP, concurrent alternating identities, stateful extensions, session and transaction isolation, exact-once side effects, exception paths, reload, and long-running memory/resource bounds. Require measured benefit on representative equivalent uncached workloads, not a guaranteed speedup for every application. Preserve the fixed original direct-path performance gate and run the complete regression/benchmarks at macroarea closure. If in-process graph restoration cannot establish isolation, evaluate a separate isolation architecture or keep that workload classic; stop adding unsafe exceptions merely to obtain a warm Laravel result.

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

### Framework acceptance — Symfony real kernel probe (candidate)

Run 49070293513 green: default classic unmodified multi-entrypoint PHP passed stock and Saker concurrency, static/global/DateTime isolation and exact-once POST fixture; CLI green. Laravel native still cold-recycles all six calls in both modes; do not represent it as accelerated. Add actual Symfony FrameworkBundle 8.2 (upstream v8.2.1 release dated 2026-12-10), Composer ^8.2.1 with PHP 8.5.13 platform, lockfile and audit artifacts, standard Kernel/MicroKernelTrait, compiled container, real routing and explicitly reset-tagged fixture service. Classic, fully booted warm kernel and request-local kernel run identical normal handle/send(false)/terminate lifecycle. Alternate identified and anonymous requests, compare service state/header/cookie/output cookies, independent boot/autoload IDs. Classic and observed cross-request isolation are strict; native execution or reuse failure remains explicit NOT_VALIDATED in exploratory probe. Not a Symfony adapter or runtime change. Cache/log paths use existing observer exclusions. Candidate fixture not executed yet; grouped checkpoint requested, full gate deferred. Next test private Ariel only without publishing proprietary code, and assess whether to retain optional experimental warm mode or use safe classic+infrastructure for unsupported workloads. Do not infer universal compatibility from a single fixture.

### Symfony dependency environment correction (candidate)

Run 49071508754 failed exclusively at Symfony dependency resolution: runner PHP 8.3 exposes ext-redis 5.3.7; Symfony Cache 8.2.1 conflicts with installed ext-redis <6.1. Symfony lifecycle was not executed. Native fixtures, legacy PHP, JIT smoke and Laravel probe completed; CLI run 49071508765 green. Invoke Composer for BOTH framework fixtures explicitly with the built PHP 8.5.13 ZTS CLI and repository php.ini, empty PHP_INI_SCAN_DIR, verify ZTS/no Redis and Composer startup; run check-platform-reqs --no-dev against actual runtime before fixture execution. Retain composer.lock, advisory blocking and audit; no ignored platform requirements or simulated Redis version. This aligns dependency resolution with the test build, not an assertion about every optional deployment extension. No changes to Zend or framework fixtures. Repeat grouped checkpoint; Symfony remains unvalidated, Laravel native remains unvalidated for reuse. Private Ariel follows after Symfony fixture results; use existing experiment/phrunner-persistent-v8 branch, pinned public Saker source and private CI, no proprietary code in public repository.

### Framework acceptance — Symfony checkpoint observed, private Ariel probe staged

Public checkpoint 49072167639 (job 150948014395) and CLI 49072167641 passed on 2ffd6a7efb71ac83f331e0ccb83b1ec9b285d86f. Composer resolved and audited real Laravel 13.46.0 and Symfony 8.2.1 against built PHP 8.5.13 ZTS. Both classic fixtures passed. Across six alternating identified/anonymous calls, both native modes had no observed isolation failures, but both recreated autoload six times; full warm mode also recreated the application/kernel six times. Both probes explicitly reported NATIVE_NOT_VALIDATED. The successful checkpoint is not evidence of reusable framework execution; no change to Zend guards or production defaults. Full regression/performance gate remains open. A private Ariel v8 probe has been committed in the existing experimental private branch: pinned public source, disposable release and synthetic DB, classic/warm/request-local lifecycle through the public two-call native HTTP contract, no old framework adapter, response/auth/query/body/cookie checks and explicit reuse markers. Private run/results not yet verified. Do not publish private source or artifacts. No timed framework comparison until functional/isolation and actual reuse are established; classic remains the reference.

### Framework recycle diagnostics (candidate; grouped validation pending)

Downloaded artifact 16658019869 from checkpoint 49072167639. Laravel warm: six bootstrap-object recycles (Illuminate Application); local: six retained output resource recycles. Symfony warm: opaque ReflectionProperty bootstrap plus runtime-state recycle; local: six runtime-state recycles. Add fixed reason codes for each existing runtime-state guard, retaining check order and decisions, and log retained Output stream reference counts. Native runtime-state fixture now checks error-handler and database-object diagnostic markers alongside existing behavioral checks. No request values, credentials, or handler contents are logged; no extension or framework exceptions to isolation are introduced. Private Ariel probe 49075683366 is already building pinned source 2ffd6a7; these diagnostic-only changes are not in that run. Full gate remains deferred.

### Ariel native HTTP first execution (2026-12-13)

Private run 49075683366 built pinned public source 2ffd6a7, prepared the disposable Ariel release and synthetic MySQL database, and returned HTTP 200 for the first identified request in all three modes. The probe then stopped on a Python test-harness shape error (PHP empty maps serialized as `[]`); no framework persistence or isolation conclusion can be drawn. Private commit f1eeae95643cb228b40c64f9c5fc1daf5ea40d0c normalizes only empty lists to empty maps, asserts exact request field contents, rejects invalid shapes, and self-tests the observed payload plus negative contamination cases before expensive compilation. Retry 49077826462 queued. In parallel, run the focused public persistent checkpoint to validate the guard reason diagnostics added in de23ef1 and the test fix in 78a965b; no full regression or macroarea benchmark yet.

### Native diagnostics validated; bounded response MIME restoration candidate

Public run 49077847540 and CLI 49077847563 green; artifact 16660971297 confirms Symfony warm/local runtime-state reason=ini, with an independent opaque ReflectionProperty fence for warm; Laravel warm Application object mutation, local Output stream refs=2. Six recycles per mode, no actual framework reuse validated. PHP 8.5.13 main/main.c registers default_mimetype as PHP_INI_ALL in SAPI globals; OnUpdateDefaultMimeTye validates CR/LF/NUL then delegates to OnUpdateString. Symfony HttpFoundation v8.2.1 Response::prepare can set it to empty for empty/informational responses. Add this single reviewed response metadata directive to existing boundary restoration, with tests for empty MIME value and original restoration in the same warm generation. This is a general HTTP behavior fix, not proof that default_mimetype caused the observed 200 JSON fixture recycles. Log exact INI directive name and failure category (never values) and changed declared-object slot/type IDs (never property values); keep other INI, object and resource fences unchanged. Negative control default_socket_timeout remains unreviewed and forces full recycle with explicit reason. Candidate requires grouped validation, no full benchmark. Private Ariel retry remains separate and pinned to earlier green source.

### Locale restoration and verified private Ariel probe

Public checkpoint 49078596328 and CLI 49078596379 green, exact source 2aa56c4. Artifact 16661591926 confirms both Symfony variants recycle all six requests due to unreviewed intl.default_locale; warm also holds opaque ReflectionProperty objects. Laravel warm Application slot 1 changes array identity (type 7 to 7), local Output stream refs=2; no warm framework acceptance. PHP 8.5.13 ext/intl registers intl.default_locale as PHP_INI_ALL, OnUpdateStringUnempty, ZTS intl_globals.default_locale. locale_set_default changes this INI entry through zend_alter_ini_entry, not ICU process default; OnUpdateStringUnempty accepts null baseline. Add only this directive to reviewed restore list; test Locale::setDefault('ja_JP'), effective locale and INI value restoration, unchanged generation on safe mutations, existing negative control. Does not claim restoration of all intl objects/error state or process-wide setlocale. Private Ariel run 49077826462 green: 12/12 responses per classic/warm/local, zero observed contamination, zero transaction residue, 12 distinct autoload generations in both native modes, 12 boot generations in warm. Private artifact 16660938298: warm 9 bootstrap-objects/3 runtime-state recycles, local 12 runtime-state recycles. Pinned public source was 2ffd6a7; retry on newer verified source for detailed diagnostics, without publishing private artifact data beyond aggregate findings. No framework-specific exemption; no full regression or benchmark yet.

### Bounded closure discard and output ownership (candidate)

While locale checkpoint 49085337916 and private Ariel diagnostic run 49085350920 are active, stage a separate generic candidate without starting another build. Review PHP 8.5.13 Zend/zend_closures.c: actual user closures release their static-variable table and bound this on normal destruction. Permit preflight of a new static real user closure only when no captured/static variables, bound this, dynamic properties, destructor or weak reference exist; fake/internal closures remain fenced. No closure is retained intentionally; the existing post-restore object survivor guard still applies. Positive fixture inserts a new capture-free closure into a tracked property, negative fixtures capture a private value or use a static local and must recycle. For output streams, php-src ext/standard/php_fopen_wrapper.c writes through current PHPWRITE, but stream references, filters and context cannot be assumed harmless. Add bounded direct ordinary object-slot diagnostics for retained output; log at most 8 owners, never property values. Existing retained output positive-response/full-recycle test now holds a declared-property owner and asserts the diagnostic. Keep output recycle and all other resource guards unchanged. These changes are not a demonstrated Laravel fix and require next grouped checkpoint.

### Locale verified; narrow error-handler unwind checkpoint

49085337916 and CLI 49085337895 green (777d0f2), including Locale restoration. Artifact 16663859500: Symfony warm/local each six error-handler runtime recycles, warm also opaque ReflectionProperty; Laravel unchanged (Application slot 1 array and retained Output). Classic and all observed HTTP identity checks pass, no framework native reuse. PHP 8.5.13 Zend/zend_builtin_functions.c set_error_handler pushes old handler and mask; restore_error_handler transfers saved zval ownership and pops both stacks. Add narrow automatic unwind only for one registration over empty baseline with saved UNDEF and exact saved mask, preflight discarded callable via existing bounded safe graph/closure rules; no invocation, no new framework exception, existing guards still enforce final state and object survival. Multiple pushes, captured closures and other unsupported graphs retain recycle. New positive/negative handler tests check actual next-request handler and boot marker; bundled with dd2bf91 closure/stream diagnostics in one focused checkpoint. Private run 49085350920 compiled then failed preparation due to stale duplicated SHA in prepare-native.sh; fixed privately in 0fc7de3 using one verified public SHA environment variable (777d0f2), retry requested. No benchmark or production acceptance. New C changes unverified.

### Verified closure/handler checkpoint; reviewed error_log restore

Public 49092744587 and CLI 49092744588 green (28cb615), including capture-free closure discard, bounded handler unwind, output owner diagnostic. Actual Laravel/Symfony probes remain six recycles per native mode with zero observed contamination. Public artifact 16667376799: Laravel local Output refs=2, owner Illuminate\\Foundation\\Http\\HtmlDumper slot=2; warm Application slot=1 array replacement. Symfony both error-handler, warm also opaque ReflectionProperty. Private 49092662021 green (pinned 777d0f2), 12/12 per mode, no observed contamination, no native reuse; private artifact 16667767191 confirms local 12 unreviewed error_log recycles, warm 9 bootstrap-objects and 3 database-object recycles. PHP 8.5.13 main/main.c registers error_log PHP_INI_ALL, OnUpdateErrorLog updates per-thread core_globals.error_log after normal open_basedir checks. Restore this one reviewed directive using existing Zend INI API; failures still fence reuse. Actual log fixture writes to a request-selected path and verifies next request restores original path and does not append its marker there, with same native boot. No promise of undoing already emitted log writes, no bypass of open_basedir. Add handler shape/stack counts and receiver class only (no callback arguments, values or paths) to explain remaining complex handlers. No output resource, DB handle or opaque-object guard relaxed. Candidate unverified; grouped checkpoint, no full regression or benchmark.

### Verified error-log restore; bounded exception handler unwind candidate

Public run 49095820540 and CLI 49095820518 passed exact source a3b43ba including actual file-log isolation. Artifact 16668344055: Laravel local six output recycles (Illuminate\\Foundation\\Http\\HtmlDumper slot 2), warm six Application slot 1 array recycles. Symfony local six error-handler recycles (baseline UNDEF, current array, one saved handler and mask; receiver Symfony\\Component\\ErrorHandler\\ErrorHandler), warm same receiver with array baseline and opaque ReflectionProperty. All observed identity checks passed; no native framework reuse. Reviewed actual Laravel v13.46.0 HtmlDumper::register: the global VarDumper handler captures both dumper and cloner; cannot treat retained stream as harmless. Symfony v8.2.1 ErrorHandler::register installs error and exception callbacks. Extend existing bounded single-handler unwind to exception stack, only over empty baseline with saved UNDEF, callable graph passes existing preflight, no callback invocation; enforce parallel error-mask depth. Existing error and object/resource fences remain, no complex handler acceptance claim. Pair test with two capture-free handlers verifies clean next request and same native generation; captured exception closure and multiple registrations must recycle. Private Ariel workflow repinned to verified a3b43ba in 17bb979; retry underway. Candidate staged for focused checkpoint, no full benchmark.

## PRIORITY: competitive decision gate (owner decision, 2026-12-13)

This section supersedes the prior native-first implementation order, not the existing safety gates or fixed historical baseline. Pause new speculative Zend state-restoration exceptions; keep classic default and experimental Native HTTP intact while measuring. Preliminary public run 49111974595 (a64bef5) and CLI 49111974616 are green; 30 valid PHP-only samples, C64 medians: classic 18,732 RPS, legacy callback 54,747, native 22,195, native tracing 23,098, native function 22,809. Planned request-limit rotations observed, no anomalous native recycle in that fixture. All real Laravel/Symfony/Ariel native probes still recycle each request; no framework acceleration claim.

Decision sequence:
1. Compare current Saker on identical workloads against Nginx+PHP-FPM, FrankenPHP classic and FrankenPHP worker on PHP-only, real Laravel, real Symfony, and private Ariel. Include Saker classic, native warm/local (if not actually persistent, label as recycled fallback), and callback with validated integration. Start with actual framework reference and fallback screening; expand to official Laravel Octane/FrankenPHP and Symfony supported worker integration, then private Ariel worker. Never equate a custom worker probe with the official integration. Use direct DB off/on ablation on identical queries and schema; include MySQL and PostgreSQL where equivalent. Keep JIT and cache separately controlled, versions/digests, matched CPU/RAM/worker counts, response parity, warm reuse, resource isolation, exact-once effects, repeated interleaved C1/C25/C100 trials, p50/p95/p99/RPS/CPU/RSS and sustained memory. Report unsupported arms explicitly; no synthetic speed claims against real apps. Preserve private code and detailed results in BaseMVC only.
2. If generic Native HTTP fails compatibility or cannot beat FrankenPHP on relevant equivalent workloads, stop prioritizing arbitrary Zend object rollback and pivot to explicit persistent Callback integrations. Keep legacy name internal for now; product-facing name can become Saker Callback/Worker. Do not silently switch classic applications to workers.
3. Build versioned opt-in integrations: Laravel Composer package (service provider and minimal entrypoint, real kernel lifecycle and scoped reset; evaluate Octane contract), Symfony Bundle/runtime integration (real kernel handle/terminate, resettable services and request stack), Ariel integration into the private framework itself (no proprietary source in public repo). Framework-specific code stays outside core Rust/Zend runtime. Use feature detection of actual Saker native function availability before loading any portable fallback; never use spoofable request headers or assume environment alone proves capability. Ordinary front controller/FPM/Apache/FrankenPHP path remains unchanged when Saker unavailable or disabled. No manual request/response arrays in application business code: adapter maps the internal callback contract to framework request/response objects, including body, headers, cookies, uploads, errors, streaming policy and termination. Document unsupported features and use classic before execution if necessary; no replay of a completed/partly executed side-effecting request.
4. Validate each adapter with strict identity/session/tenant/auth/body/header/cookie isolation, error and shutdown behavior, scoped services and statics, DB transaction/connection cleanup, concurrency, multiworker reuse, sustained memory and exact-once side effects; normal PHP execution without Saker must pass. Only benchmark persistent arms with demonstrated reuse and correct results. Compare every adapter against its best supported FrankenPHP equivalent, not merely FrankenPHP classic. Retain actual runtime/extension versions and raw artifacts.
5. Go/no-go: owner requires a meaningful performance advantage over FrankenPHP, including if we pivot to Callback. Proposed screening target +20% median RPS on comparable realistic workloads with no material p95/p99, resource or correctness regression (not a claimed measured value or fixed owner threshold). If not competitive after profiling and bounded optimization, stop/reassess the project rather than adding indefinite complexity. Do not close the macroarea, release, or claim victory on green exploratory CI alone.

First implementation slice: matched current-runtime reference screening on real Laravel/Symfony and private Ariel; worker and adapter results remain explicitly provisional until proper lifecycle acceptance. Full matrix and fixed original regression gate remain required for final decision.

## Callback adapter pivot — owner approval

Screening 49116525788 / private 49116573271 green, but no native warm/local reuse on any framework. Symfony diagnostic Franken warm C64 18,261 RPS; Saker classic 4,377. Laravel Franken warm failed correctness and local failed under load; Ariel both worker probes returned 500. Neither failure is proof of a general FrankenPHP defect. Owner explicitly approves simple PHP-only README, three opt-in callback integrations, Ariel only on private experiment branch, matched Franken worker warm/local comparison with correctness before throughput. Stage Laravel/Symfony adapter package, shared HTTP mapping and portable normal front controller fallback. Initial stateless buffered subset only; explicit unsupported features, no hidden replay, no production claim. Keep full original regression gate and official worker integrations as later mandatory comparison. Adapter candidates require actual real-framework CI and strict reuse/response checks.

## Distribution decision — three independent public Composer adapters

Owner will create the dedicated Saker Server GitHub account/organization and server repository. Do not create repositories or publish packages until the owner supplies that namespace and confirms release readiness. The current combined adapters/php package is a temporary development harness, not the intended distribution. Ariel's current App/Core/SakerCallback.php implementation stays only in BaseMVC experiment/phrunner-persistent-v8 for validation; no main merge.

After adapter lifecycle, portability and competitive benchmarks pass, extract each adapter into its own public repository under the new organization. Proposed repository/package names (provisional, not registered):
- saker-server/laravel-adapter
- saker-server/symfony-adapter
- saker-server/ariel-adapter

Each repository has independent composer.json, PSR-4 namespace, explicit supported framework/PHP and Saker callback contract versions, tagged releases, changelog, license, README with composer require and minimal opt-in entrypoint, standalone unit and integration CI against supported framework versions, and compatibility tests on Saker classic, PHP-FPM and FrankenPHP. Keep the server runtime independent from all three packages. Use Composer/Packagist release workflow after namespace and licensing review. Do not publish a fourth shared package merely for convenience; choose narrowly shared portable code/versioned contract or duplication where needed to preserve independent release and install paths.

Public Ariel adapter contains only its integration glue and documented framework interfaces, no BaseMVC proprietary framework code, customer code, credentials, private Composer lockfiles or private fixtures. It must not require a nonpublic framework package through public package resolution; the consuming Ariel application already provides the compatible classes. Its full integration and performance CI stays in private BaseMVC, pinning the public adapter release/commit, with sanitized public tests for capability detection and HTTP contract. Review IP/license and public package contents before extraction. Remove the temporary in-framework adapter only after installing and validating the external package on the experiment branch. Main stays untouched until explicitly approved.

Non-Saker and disabled classic paths must continue their original framework entrypoint, without Saker-specific setup/worker state. Detect real internal registration functions, not a request header or mere environment flag. Do not compromise isolation, response correctness, or no-replay rules for distribution simplicity. Current benchmark runs 49169564362 (Laravel/Symfony) and 49169747453 (private Ariel) are still building; package split is a future release milestone, not evidence of successful adapter tests. No extra heavy CI for this documentation-only change.


### Experimental automatic registration checkpoint

`[php].persistent_auto = true` currently enables internal registration functions within the full classic Zend request lifecycle. Development-only checkpoint, not a performance mode: every request executes its approved entrypoint once, dispatches the callback under real request data, then classic shutdown. No synthetic bootstrap, replay or retained context. Both legacy value callbacks and explicit `native_http:true` supported. Multiple entrypoints and conditional/no registration independent; duplicate registration rejected. Cannot combine explicit `persistent=true` or separate legacy bootstrap. Response caching conservatively disabled in this experiment. Omitted option unchanged. Automatic resident promotion and generation/entrypoint affinity remain pending; do not use as production acceleration.


### Automatic resident promotion (batch B candidate)

Experimental `persistent_auto=true` now attempts residency only after a successful real classic request actually registered an unconditional native callback and its exact compiled entrypoint was declaration-only: `saker_on_request(static function () { /* request */ }, true);` with no captures, static locals, top-level branches/includes/other calls, or configured auto prepend/append. Next request revalidates freshly compiled declaration before initializing a neutral resident context; no synthetic application handler execution, no replay of first request, no first-request globals retained. A thread owns one entrypoint at a time; a different entrypoint evicts before any execution. Reload observer fences generations and rotation, marker optional in auto only. Complex two-call/bootstrap/adapter and conditional registrations remain full classic. No production/default change or universal automatic compatibility claim; the next milestone is a safe explicit request-independent factory contract and framework integration.
