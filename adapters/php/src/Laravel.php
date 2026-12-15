<?php
declare(strict_types=1);
namespace Saker\Callback;

use Illuminate\Foundation\Application;
use Illuminate\Contracts\Http\Kernel;
use Illuminate\Http\Request as LaravelRequest;
use Illuminate\Support\Facades\Facade;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;

final class Laravel
{
    /** Release all materialized PDOs without resolving lazy connections. */
    public static function releaseDatabase(Application $app): void
    {
        if (!$app->resolved('db')) return;
        $failure = null;
        foreach ($app->make('db')->getConnections() as $db) {
            $write = $read = $direct = null;
            try {
                // Preserve Laravel's nested rollback events and callbacks.
                while (($level = $db->transactionLevel()) > 0) {
                    $db->rollBack();
                    if ($db->transactionLevel() >= $level) {
                        throw new \RuntimeException('Database rollback made no progress');
                    }
                }
                // Raw getters deliberately do not instantiate lazy PDOs.
                // Laravel 13 also has a separate direct connection.
                $write = $db->getRawPdo();
                $read = $db->getRawReadPdo();
                $direct = method_exists($db, 'getRawDirectPdo') ? $db->getRawDirectPdo() : null;
                if ($write instanceof \PDO && $write->inTransaction()) $write->rollBack();
                if ($read instanceof \PDO && $read !== $write && $read->inTransaction()) $read->rollBack();
                if ($direct instanceof \PDO && $direct !== $write && $direct !== $read && $direct->inTransaction()) $direct->rollBack();
                $db->flushQueryLog();
                $db->forgetRecordModificationState();
            } catch (\Throwable $e) {
                $failure ??= $e;
            } finally {
                // A failed cleanup on one connection must not prevent release
                // of other connections. The native boundary recycles on error.
                try { $db->disconnect(); }
                catch (\Throwable $e) { $failure ??= $e; }
                unset($write, $read, $direct);
            }
        }
        if ($failure !== null) throw $failure;
    }

    /** Stateless routes only. Audit custom singletons; provide reset hook for mutable app state. */
    public static function serve(callable $factory, bool $warm = false, ?callable $reset = null, bool $sandbox = false): bool
    {
        if ($sandbox) return LaravelSandbox::serve($factory,$reset);
        $nativeWarm = $warm && Http::nativeWarm();
        // Timing-only synthetic CI ablation, never production behavior.
        $diagWarmReset = $nativeWarm && getenv('GITHUB_ACTIONS') === 'true' && getenv('ISEKAI_DIAGNOSTIC_DIRTY_REUSE') === '1' && getenv('ISEKAI_DIAGNOSTIC_WARM_RESET') === '1';
        $boot = static function () use ($factory, $warm, $nativeWarm): Application|array {
            $app = $factory();
            Application::setInstance($app);
            Facade::clearResolvedInstances();
            Facade::setFacadeApplication($app);
            if ($warm) {
                $app->instance('request', LaravelRequest::create('/'));
                $app->make(Kernel::class)->bootstrap();
            }
            if ($nativeWarm) {
                // Carbon uses constant-expression defaults. Materialize its
                // real Zend static table before the native baseline, without
                // constructing a date, touching the clock or running a route.
                foreach ([\Carbon\Carbon::class, \Carbon\CarbonImmutable::class, \Illuminate\Support\Carbon::class] as $dateClass) {
                    (new \ReflectionClass($dateClass))->getStaticProperties();
                }
                // JsonResponse can inherit an OPcache immutable class entry
                // with lazy runtime statics and unresolved constant flags.
                // Materialize only known neutral class metadata before snapshot.
                foreach ([\Symfony\Component\HttpFoundation\JsonResponse::class, \Illuminate\Http\JsonResponse::class] as $responseClass) {
                    (new \ReflectionClass($responseClass))->getStaticProperties();
                }
                // Materialize the ordinary auth/view manager graph before
                // snapshot. Their service-provider closures form cycles if
                // the entire graph is first created and dropped per request.
                // No guard, user, view render or database query is resolved.
                foreach (['auth','view'] as $service) {
                    if ($app->bound($service)) $app->make($service);
                }
                // Capture only neutral container registries in this owning world.
                $baseline = (static function (Application $app): array {
                    return [
                        'resolved'=>$app->resolved, 'bindings'=>$app->bindings,
                        'instances'=>$app->instances, 'scopedInstances'=>$app->scopedInstances,
                        'aliases'=>$app->aliases, 'abstractAliases'=>$app->abstractAliases,
                        'methodBindings'=>$app->methodBindings, 'extenders'=>$app->extenders,
                        'tags'=>$app->tags, 'buildStack'=>$app->buildStack, 'with'=>$app->with,
                        'contextual'=>$app->contextual, 'contextualAttributes'=>$app->contextualAttributes,
                        'reboundCallbacks'=>$app->reboundCallbacks,
                        'globalBeforeResolvingCallbacks'=>$app->globalBeforeResolvingCallbacks,
                        'globalResolvingCallbacks'=>$app->globalResolvingCallbacks,
                        'globalAfterResolvingCallbacks'=>$app->globalAfterResolvingCallbacks,
                        'beforeResolvingCallbacks'=>$app->beforeResolvingCallbacks,
                        'resolvingCallbacks'=>$app->resolvingCallbacks,
                        'afterResolvingCallbacks'=>$app->afterResolvingCallbacks,
                        'afterResolvingAttributeCallbacks'=>$app->afterResolvingAttributeCallbacks,
                        'environmentResolver'=>$app->environmentResolver,
                        'checkedForAttributeBindings'=>$app->checkedForAttributeBindings,
                        'checkedForSingletonOrScopedAttributes'=>$app->checkedForSingletonOrScopedAttributes,
                    ];
                })->bindTo(null, \Illuminate\Container\Container::class)($app);
                $applicationBaseline = (static function (Application $app): array {
                    return [
                        'serviceProviders'=>$app->serviceProviders,
                        'loadedProviders'=>$app->loadedProviders,
                        'deferredServices'=>$app->deferredServices,
                        'registeredCallbacks'=>$app->registeredCallbacks,
                        'bootingCallbacks'=>$app->bootingCallbacks,
                        'bootedCallbacks'=>$app->bootedCallbacks,
                        'terminatingCallbacks'=>$app->terminatingCallbacks,
                    ];
                })->bindTo(null, Application::class)($app);
                // Rebinding the neutral Request can itself replace its
                // resolvers with closures. Preserve their actual initial values.
                $requestBaseline = (static function (LaravelRequest $request): array {
                    return [$request->userResolver, $request->routeResolver];
                })->bindTo(null, LaravelRequest::class)($baseline['instances']['request']);
                // Macro registrations and the HTTP foundation's static
                // request configuration belong to the neutral bootstrap.
                $requestStatics = (static function (): array {
                    return [
                        'macros'=>LaravelRequest::$macros,
                        'formats'=>LaravelRequest::$formats,
                        'trustedProxies'=>LaravelRequest::$trustedProxies,
                        'trustedHostPatterns'=>LaravelRequest::$trustedHostPatterns,
                        'trustedHosts'=>LaravelRequest::$trustedHosts,
                        'httpMethodParameterOverride'=>LaravelRequest::$httpMethodParameterOverride,
                        'allowedHttpMethodOverride'=>LaravelRequest::$allowedHttpMethodOverride,
                        'requestFactory'=>LaravelRequest::$requestFactory,
                    ];
                })->bindTo(null, LaravelRequest::class)();
                $baseStatics = (static function (): array {
                    return [
                        'trustedHeaderSet'=>Request::$trustedHeaderSet,
                        'trustedHostsLiterals'=>Request::$trustedHostsLiterals,
                        'trustedHostsRegexps'=>Request::$trustedHostsRegexps,
                        'writingBags'=>Request::$writingBags,
                    ];
                })->bindTo(null, Request::class)();
                return [$app, $baseline, $applicationBaseline, $requestBaseline, $requestStatics, $baseStatics];
            }
            return $app;
        };
        return Http::register($boot, static function (Application|array $resident, Request $request) use ($warm, $reset, $nativeWarm, $diagWarmReset): Response {
            if ($nativeWarm) [$app, $baseline, $applicationBaseline, $requestBaseline, $requestStatics, $baseStatics] = $resident;
            else $app = $resident;
            $kernel = $app->make(Kernel::class);
            $request = LaravelRequest::createFromBase($request);
            try {
                $response = $kernel->handle($request);
                $kernel->terminate($request, $response);
                if ($request->hasSession()) throw new \RuntimeException('Stateful Laravel session requires classic PHP');
                return $response;
            } finally {
                try {
                    if ($reset !== null) $reset($app);
                    self::releaseDatabase($app);
                    if ($app->resolved('auth')) $app->make('auth')->forgetGuards();
                    if ($app->resolved('cookie')) $app->make('cookie')->flushQueuedCookies();
                    $app->forgetScopedInstances();
                    if ($app->resolved('router')) {
                        $router = $app->make('router');
                        if ($route = $router->current()) {
                            $route->flushController();
                            foreach (array_keys($route->parameters()) as $p) $route->forgetParameter($p);
                        }
                        // Version-specific Laravel 13 lifecycle cleanup; guarded by fixture CI.
                        (function () { $this->currentRequest = null; $this->current = null; })->call($router);
                    }
                    $app->forgetInstance('route');
                    $app->instance('request', $nativeWarm && !$diagWarmReset ? $baseline['instances']['request'] : LaravelRequest::create('/'));
                    if (class_exists(\Illuminate\Support\Once::class, false)) \Illuminate\Support\Once::flush();
                    if ($nativeWarm && !$diagWarmReset) {
                        // Restore known Laravel registries after lifecycle and DB
                        // cleanup. Native nested object and global guards remain.
                        (static function (Application $app, array $baseline): void {
                            foreach ($baseline as $name => $value) $app->{$name} = $value;
                        })->bindTo(null, \Illuminate\Container\Container::class)($app, $baseline);
                        (static function (Application $app, array $baseline): void {
                            foreach ($baseline as $name => $value) $app->{$name} = $value;
                        })->bindTo(null, Application::class)($app, $applicationBaseline);
                        (static function (LaravelRequest $request, array $baseline): void {
                            [$request->userResolver, $request->routeResolver] = $baseline;
                        })->bindTo(null, LaravelRequest::class)($baseline['instances']['request'], $requestBaseline);
                        (static function (array $baseline): void {
                            foreach ($baseline as $name => $value) LaravelRequest::${$name} = $value;
                        })->bindTo(null, LaravelRequest::class)($requestStatics);
                        (static function (array $baseline): void {
                            foreach ($baseline as $name => $value) Request::${$name} = $value;
                        })->bindTo(null, Request::class)($baseStatics);
                    }
                    if (!$warm) $app->flush();
                } finally {
                    Facade::clearResolvedInstances();
                    if (!$warm) {
                        Facade::setFacadeApplication(null);
                        Application::setInstance(null);
                    }
                }
            }
        }, $warm);
    }
}
