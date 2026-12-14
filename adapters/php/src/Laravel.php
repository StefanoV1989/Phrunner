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
