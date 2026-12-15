<?php
declare(strict_types=1);
namespace Saker\Callback;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Kernel;
use Symfony\Component\DependencyInjection\Container;
use Symfony\Component\HttpKernel\ControllerMetadata\ArgumentMetadataFactory;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\DependencyInjection\ServicesResetter;

final class Symfony
{
    /**
     * Experimental Symfony 8.2.1 compiled dispatcher metadata prewarm.
     * Only explicitly approved service IDs, never dispatch an event or
     * run an HTTP request. Service constructors run in neutral bootstrap.
     * All retained objects, closures and static state remain audited.
     * No automatic production adoption or fallback after side effects.
     */
    private static function prewarmDispatcher(Container $container): array
    {
        $class = \Symfony\Component\EventDispatcher\CompiledEventDispatcher::class;
        $dispatcher = $container->get('event_dispatcher');
        if (get_class($dispatcher) !== $class ||
            !class_exists(\Composer\InstalledVersions::class) ||
            \Composer\InstalledVersions::getVersion('symfony/event-dispatcher') !== '8.2.1.0') {
            throw new \RuntimeException('Unsupported compiled dispatcher version');
        }
        $allowed = array_fill_keys(explode(',', (string)getenv('ISEKAI_SYMFONY_LISTENER_ALLOWLIST')), true);
        $baseline = (static function ($dispatcher, array $allowed): array {
            if ($dispatcher->dispatcher !== null || $dispatcher->services !== [] || $dispatcher->optimized !== []) {
                throw new \RuntimeException('Dispatcher is not in neutral initial state');
            }
            // Keep Symfony's own lazy closures for non-approved IDs. They
            // must not resolve during startup. Approved listeners are bound
            // exactly as Symfony would bind them on the first actual event.
            foreach ($dispatcher->listeners as $event => $priorities) {
                $dispatcher->optimize($event);
                $i = 0;
                foreach ($priorities as $listeners) {
                    foreach ($listeners as [$id, $method]) {
                        if (isset($allowed[$id])) {
                            $service = $dispatcher->services[$id] ??= $dispatcher->locator->get($id);
                            if (!is_object($service) || !method_exists($service, $method) || !is_callable([$service, $method])) {
                                throw new \RuntimeException('Unsupported compiled listener callable');
                            }
                            $dispatcher->optimized[$event][$i] = $service->$method(...);
                        }
                        ++$i;
                    }
                }
            }
            return [$dispatcher->services, $dispatcher->optimized];
        })->bindTo(null, $class)($dispatcher, $allowed);
        // Kernel's shared HTTP infrastructure can now reference the fully
        // prepared dispatcher; no controller or event is executed here.
        if ($container->has('http_kernel')) $container->get('http_kernel');
        // Preserve approved neutral cache. Drop any request-resolved lazy
        // listeners after normal kernel.reset; never retain their instances.
        $restore = (static function ($dispatcher, array $baseline): void {
            if ($dispatcher->dispatcher !== null) {
                throw new \RuntimeException('Compiled dispatcher changed during request');
            }
            [$dispatcher->services, $dispatcher->optimized] = $baseline;
        })->bindTo(null, $class);
        return [$dispatcher, $baseline, $restore];
    }

    /** Warm mode requires audited kernel.reset services and application reset hook. */
    public static function serve(callable $factory, bool $warm = false, ?callable $reset = null, bool $sandbox = false): bool
    {
        if ($sandbox) return SymfonySandbox::serve($factory, $reset);
        $nativeWarm = $warm && Http::nativeWarm();
        // Timing-only synthetic CI ablation, never production behavior.
        $diagWarmReset = $nativeWarm && getenv('GITHUB_ACTIONS') === 'true' && getenv('ISEKAI_DIAGNOSTIC_DIRTY_REUSE') === '1' && getenv('ISEKAI_DIAGNOSTIC_WARM_RESET') === '1';
        $boot = static function () use ($factory, $nativeWarm): Kernel|array {
            $kernel = $factory();
            if (!$nativeWarm) return $kernel;
            // FrameworkBundle::boot() skips ErrorHandler::register() when
            // SymfonyRuntime is installed, assuming its front controller
            // already installed the handler. Native SAPI bypasses that front
            // controller. Match the bundle's ordinary registration before
            // boot so its configurator builds the neutral logger graph.
            // Never replace a custom application handler.
            if (class_exists(\Symfony\Component\Runtime\SymfonyRuntime::class)
                && get_error_handler() === null) {
                \Symfony\Component\ErrorHandler\ErrorHandler::register(null, false);
            }
            $kernel->boot();
            $container = $kernel->getContainer();
            // Force materialization of the metadata class's static table,
            // not an artificial HTTP request and not a route/controller call.
            // Reflection is temporary; no opaque reflector is retained.
            foreach ([ArgumentMetadataFactory::class, \Symfony\Component\HttpFoundation\JsonResponse::class] as $metadataClass) {
                (new \ReflectionClass($metadataClass))->getStaticProperties();
            }
            $stack = $container->get('request_stack');
            if (!$stack instanceof RequestStack || $stack->getCurrentRequest() !== null) {
                throw new \RuntimeException('Native warm bootstrap requires a neutral request stack');
            }
            $dispatcherState = null;
            if (getenv('ISEKAI_SYMFONY_NEUTRAL_SERVICES') === '1') {
                // Symfony 8.2 compiled dispatchers lazily cache service
                // callables after the first event. Retaining a cold one in
                // the bootstrap snapshot causes unsupported graph mutation.
                // Do not execute events or initialize arbitrary listeners.
                // Test the router's compiled matcher separately, using the
                // neutral bootstrap context and exact framework class.
                if ($container->has('router')) {
                    $router = $container->get('router');
                    if (get_class($router) !== \Symfony\Component\Routing\DependencyInjection\Router::class) {
                        throw new \RuntimeException('Unsupported neutral router implementation');
                    }
                    $router->getMatcher();
                }
                if (getenv('ISEKAI_SYMFONY_PREWARM_DISPATCHER') === '1') {
                    $dispatcherState = self::prewarmDispatcher($container);
                }
            }
            // Snapshot after resolving the neutral stack. In Symfony 8.2
            // ServicesResetter caches temporary ReflectionClass objects.
            $baseline = (static function (Container $container): array {
                return [$container->services, $container->privates];
            })->bindTo(null, Container::class)($container);
            $reflectors = (static function (): array {
                return ServicesResetter::$reflectors;
            })->bindTo(null, ServicesResetter::class)();
            return [$kernel, $container, $baseline, $stack, $reflectors, $dispatcherState];
        };
        return Http::register($boot, static function (Kernel|array $resident, Request $request) use ($warm, $reset, $nativeWarm, $diagWarmReset): Response {
            if ($nativeWarm) [$kernel, $container, $baseline, $stack, $reflectors, $dispatcherState] = $resident;
            else $kernel = $resident;
            try {
                $phase = Http::phaseStart();
                $response = $kernel->handle($request);
                Http::phaseEnd('kernel_handle', $phase);
                $phase = Http::phaseStart();
                $kernel->terminate($request, $response);
                Http::phaseEnd('kernel_terminate', $phase);
                return $response;
            } finally {
                $resetPhase = Http::phaseStart();
                try {
                    if ($reset !== null) $reset($kernel);
                } finally {
                    // Framework's boot() performs pending service reset when
                    // the previous main request has left the request stack.
                    if ($warm) $kernel->boot();
                    else $kernel->shutdown();
                    if ($nativeWarm && !$diagWarmReset) {
                        if ($dispatcherState !== null) {
                            [$dispatcher, $dispatcherBaseline, $restoreDispatcher] = $dispatcherState;
                            $restoreDispatcher($dispatcher, $dispatcherBaseline);
                        }
                        // RequestStack::pop uses array_pop by reference. Do
                        // not mask an unbalanced request stack: only detach
                        // the empty reference cell left by normal dispatch.
                        (static function (RequestStack $stack): void {
                            if ($stack->requests !== []) {
                                throw new \RuntimeException('Unbalanced Symfony request stack');
                            }
                            unset($stack->requests);
                            $stack->requests = [];
                        })->bindTo(null, RequestStack::class)($stack);
                        // Do not carry request-created ReflectionClass objects
                        // across native boundaries. Restore the neutral cache.
                        (static function (array $baseline): void {
                            ServicesResetter::$reflectors = $baseline;
                        })->bindTo(null, ServicesResetter::class)($reflectors);
                        // Drop request-created service references only after
                        // kernel.reset. Existing objects are independently
                        // audited by the native snapshot and survivor checks.
                        (static function (Container $container, array $baseline): void {
                            [$container->services, $container->privates] = $baseline;
                        })->bindTo(null, Container::class)($container, $baseline);
                    }
                    Http::phaseEnd('kernel_reset', $resetPhase);
                }
            }
        }, $warm);
    }
}
