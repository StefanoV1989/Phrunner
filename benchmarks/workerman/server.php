<?php
declare(strict_types=1);

require __DIR__ . '/vendor/autoload.php';
require __DIR__ . '/../../applications/benchmark/bootstrap.php';

use Workerman\Worker;
use Workerman\Protocols\Http\Request;
use Workerman\Protocols\Http\Response;
use Workerman\Connection\TcpConnection;

$worker = new Worker('http://127.0.0.1:18082');
$worker->count = 4;
$worker->name = 'phrunner-bench-workerman';
$worker->onWorkerStart = static function (Worker $worker): void {
    // This is intentional: persistent Workerman can prepare application data once.
    $catalogs = [172 => benchmark_routes(172), 5000 => benchmark_routes(5000)];
    $middleware = benchmark_middleware();
    $worker->onMessage = static function (TcpConnection $connection, Request $request) use ($catalogs, $middleware): void {
        if ($request->path() === '/version') {
            $body = json_encode(['php' => PHP_VERSION, 'zts' => (bool)PHP_ZTS, 'sapi' => PHP_SAPI, 'opcache' => function_exists('opcache_get_status') && (bool)opcache_get_status(false), 'jit' => ini_get('opcache.jit')]);
            $connection->send(new Response(200, ['Content-Type' => 'application/json'], $body));
            return;
        }
        $body = benchmark_dispatch($request->path(), $catalogs, $middleware);
        $connection->send(new Response($body === null ? 404 : 200, ['Content-Type' => 'application/json'], $body ?? '{"ok":false}'));
    };
};
Worker::runAll();
