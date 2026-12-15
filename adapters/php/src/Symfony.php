<?php
declare(strict_types=1);
namespace Saker\Callback;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Kernel;
use Symfony\Component\DependencyInjection\Container;
use Symfony\Component\HttpKernel\ControllerMetadata\ArgumentMetadataFactory;

final class Symfony
{
    /** Warm mode requires audited kernel.reset services and application reset hook. */
    public static function serve(callable $factory, bool $warm = false, ?callable $reset = null, bool $sandbox = false): bool
    {
        if ($sandbox) return SymfonySandbox::serve($factory, $reset);
        $nativeWarm = $warm && getenv('SAKER_EXPERIMENTAL_FIXED32') === '1';
        $boot = static function () use ($factory, $nativeWarm): Kernel|array {
            $kernel = $factory();
            if (!$nativeWarm) return $kernel;
            // Register the framework error handler before the native snapshot.
            $kernel->boot();
            $container = $kernel->getContainer();
            // Force materialization of the metadata class's static table,
            // not an artificial HTTP request and not a route/controller call.
            // Reflection is temporary; no opaque reflector is retained.
            (new \ReflectionClass(ArgumentMetadataFactory::class))->getStaticProperties();
            $baseline = (static function (Container $container): array {
                return [$container->services, $container->privates];
            })->bindTo(null, Container::class)($container);
            return [$kernel, $container, $baseline];
        };
        return Http::register($boot, static function (Kernel|array $resident, Request $request) use ($warm, $reset, $nativeWarm): Response {
            if ($nativeWarm) [$kernel, $container, $baseline] = $resident;
            else $kernel = $resident;
            try {
                $response = $kernel->handle($request);
                $kernel->terminate($request, $response);
                return $response;
            } finally {
                try {
                    if ($reset !== null) $reset($kernel);
                } finally {
                    // Framework's boot() performs pending service reset when
                    // the previous main request has left the request stack.
                    if ($warm) $kernel->boot();
                    else $kernel->shutdown();
                    if ($nativeWarm) {
                        // Drop request-created service references only after
                        // kernel.reset. Existing objects are independently
                        // audited by the native snapshot and survivor checks.
                        (static function (Container $container, array $baseline): void {
                            [$container->services, $container->privates] = $baseline;
                        })->bindTo(null, Container::class)($container, $baseline);
                    }
                }
            }
        }, $warm);
    }
}
