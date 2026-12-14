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
    /** Shared safe DB cleanup; release native physical leases, never retain user transaction. */
    public static function releaseDatabase(Application $app): void
    {
    if ($app->resolved('db')) {
        foreach ($app->make('db')->getConnections() as $db) {
            try {
                while ($db->transactionLevel() > 0) $db->rollBack();
                foreach ([$db->getRawPdo(), $db->getRawReadPdo()] as $pdo) {
                    if ($pdo instanceof \PDO && $pdo->inTransaction()) $pdo->rollBack();
                }
                $db->flushQueryLog();
                $db->forgetRecordModificationState();
            } finally { $db->disconnect(); }
        }
    }
    }

    /** Stateless routes only. Audit custom singletons; provide reset hook for mutable app state. */
    public static function serve(callable $factory, bool $warm = false, ?callable $reset = null, bool $sandbox = false): bool
    {
        if ($sandbox) return LaravelSandbox::serve($factory,$reset);
        $boot = static function () use ($factory, $warm): Application {
            $app = $factory();
            Application::setInstance($app);
            Facade::clearResolvedInstances();
            Facade::setFacadeApplication($app);
            if ($warm) {
                $app->instance('request', LaravelRequest::create('/'));
                $app->make(Kernel::class)->bootstrap();
            }
            return $app;
        };
        return Http::register($boot, static function (Application $app, Request $request) use ($warm, $reset): Response {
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
                    $app->instance('request', LaravelRequest::create('/'));
                    if (class_exists(\Illuminate\Support\Once::class, false)) \Illuminate\Support\Once::flush();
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
