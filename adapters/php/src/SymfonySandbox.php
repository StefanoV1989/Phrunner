<?php
declare(strict_types=1);
namespace Saker\Callback;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Kernel;

/**
 * Experimental request-local Symfony container on a resident pristine kernel
 * prototype. The factory MUST return an unbooted kernel; its custom properties
 * and clone hooks must not share mutable request state. Never clone a live
 * container or claim isolation of arbitrary PHP statics/extension state.
 */
final class SymfonySandbox
{
    public static function serve(callable $factory, ?callable $reset = null): bool
    {
        if (!Http::available()) return false;
        $boot = static function () use ($factory): Kernel {
            $prototype = $factory();
            if (!$prototype instanceof Kernel) throw new \LogicException('Expected Symfony Kernel');
            // The prototype must not retain a booted container. A normal
            // unbooted Symfony kernel throws LogicException on getContainer().
            try {
                $prototype->getContainer();
            } catch (\LogicException) {
                return $prototype;
            }
            throw new \LogicException('Symfony sandbox requires an unbooted kernel prototype');
        };
        return Http::register($boot, static function (Kernel $prototype, Request $request) use ($reset): Response {
            $kernel = clone $prototype;
            try {
                $response = $kernel->handle($request);
                $kernel->terminate($request, $response);
                if ($request->hasSession()) throw new \RuntimeException('Stateful session requires classic PHP');
                return $response;
            } finally {
                try {
                    if ($reset !== null) $reset($kernel);
                } finally {
                    $kernel->shutdown();
                }
            }
        }, true);
    }
}
