<?php
declare(strict_types=1);
namespace Saker\Callback;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Kernel;

final class Symfony
{
    /** Warm mode requires audited kernel.reset services and application reset hook. */
    public static function serve(callable $factory, bool $warm = false, ?callable $reset = null, bool $sandbox = false): bool
    {
        if ($sandbox) return SymfonySandbox::serve($factory, $reset);
        $boot = static function () use ($factory, $warm): Kernel {
            $kernel = $factory();
            // FrameworkBundle registers its error handler during boot.
            if ($warm && getenv('SAKER_EXPERIMENTAL_FIXED32') === '1') $kernel->boot();
            return $kernel;
        };
        return Http::register($boot, static function (Kernel $kernel, Request $request) use ($warm, $reset): Response {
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
                }
            }
        }, $warm);
    }
}
