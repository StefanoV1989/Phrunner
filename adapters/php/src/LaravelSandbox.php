<?php
declare(strict_types=1);
namespace Saker\Callback;

use Illuminate\Foundation\Application;
use Illuminate\Contracts\Http\Kernel;
use Illuminate\Contracts\Events\Dispatcher;
use Illuminate\Http\Request as LaravelRequest;
use Laravel\Octane\ApplicationFactory;
use Laravel\Octane\ApplicationGateway;
use Laravel\Octane\CurrentApplication;
use Laravel\Octane\OctaneServiceProvider;
use Laravel\Octane\Events\OperationReleased;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;

/**
 * Experimental Laravel sandbox: reuse Octane's application factory, gateway,
 * request lifecycle events and listeners, not its FrankenPHP transport.
 * Shallow application clone is NOT an isolation boundary for arbitrary objects.
 */
final class LaravelSandbox
{
    public static function serve(callable $factory, ?callable $reset = null): bool
    {
        if (!Http::available()) return false;
        if (!class_exists(ApplicationFactory::class) || !class_exists(ApplicationGateway::class)) {
            throw new \LogicException('Sandbox requires laravel/octane 2.27-compatible lifecycle and provider');
        }
        $boot = static function () use ($factory): array {
            $root = $factory();
            if (!$root instanceof Application) throw new \LogicException('Expected Laravel Application');
            CurrentApplication::set($root);
            $applicationFactory = new ApplicationFactory($root->basePath());
            $applicationFactory->bootstrap($root);
            if (!$root->getProvider(OctaneServiceProvider::class)) {
                throw new \LogicException('Register OctaneServiceProvider for sandbox mode');
            }
            $applicationFactory->warm($root);
            return [$root, $root->make('request')];
        };
        return Http::register($boot, static function (array $resident, Request $request) use ($reset): Response {
            [$root,$bootRequest] = $resident;
            $sandbox = clone $root;
            CurrentApplication::set($sandbox);
            $request = LaravelRequest::createFromBase($request);
            $gateway = new ApplicationGateway($root,$sandbox);
            try {
                $response = $gateway->handle($request);
                $gateway->terminate($request,$response);
                if ($request->hasSession()) throw new \RuntimeException('Stateful session requires classic PHP');
                return $response;
            } finally {
                try {
                    if ($reset !== null) $reset($sandbox);
                    // RequestTerminated is dispatched on the success path by
                    // the gateway. Explicit DB cleanup also runs on failures.
                    Laravel::releaseDatabase($sandbox);
                    if ($root->resolved('db') && (!$sandbox->resolved('db') ||
                        $root->make('db') !== $sandbox->make('db'))) {
                        Laravel::releaseDatabase($root);
                    }
                } finally {
                    try {
                        $sandbox->flush();
                        if ($root->resolved('view.engine.resolver')) {
                            $root->make('view.engine.resolver')->forget('blade');
                            $root->make('view.engine.resolver')->forget('php');
                        }
                        $root->instance('request',$bootRequest);
                        if ($root->resolved('router')) {
                            $router=$root->make('router');
                            if ($route=$router->current()) {
                                $route->flushController();
                                foreach (array_keys($route->parameters()) as $key) $route->forgetParameter($key);
                            }
                            (function () { $this->currentRequest=null; $this->current=null; })->call($router);
                            $router->setContainer($root);
                        }
                        if ($root->resolved('auth')) $root->make('auth')->forgetGuards();
                        if ($root->resolved('cookie')) $root->make('cookie')->flushQueuedCookies();
                        $root->forgetScopedInstances();
                        $root->forgetInstance('route');
                        if ($root->resolved(Kernel::class)) $root->make(Kernel::class)->setApplication($root);
                        if (class_exists(\Illuminate\Support\Once::class,false)) \Illuminate\Support\Once::flush();
                    } finally {
                        CurrentApplication::set($root);
                    }
                    // Unlike Octane's transport Worker, do not swallow errors
                    // after handling: Saker must recycle on cleanup failure.
                    if ($root->bound(Dispatcher::class)) {
                        $root->make(Dispatcher::class)->dispatch(new OperationReleased($root));
                    }
                }
            }
        }, true);
    }
}
