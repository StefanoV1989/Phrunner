<?php
declare(strict_types=1);

/*
 * PHrunner's public experimental Laravel adapter. No modifications to Laravel's
 * kernel, router, controller, model, vendor files or normal public/index.php.
 * Use Octane's upstream worker lifecycle rather than inventing a shallow clone.
 * Buffered HTTP only: sessions/cookie requests, multipart and streaming are
 * intentionally rejected until their complete SAPI lifecycle is supported.
 */
use Illuminate\Foundation\Application;
use Illuminate\Http\Request;
use Laravel\Octane\ApplicationFactory;
use Laravel\Octane\Contracts\StoppableClient;
use Laravel\Octane\OctaneResponse;
use Laravel\Octane\RequestContext;
use Laravel\Octane\Worker;

$_ENV['APP_RUNNING_IN_CONSOLE'] = false;
require_once dirname(__DIR__).'/vendor/autoload.php';

final class PHrunnerOctaneClient implements StoppableClient
{
    public bool $poisoned = false;

    public function marshalRequest(RequestContext $context): array
    {
        $r = $context->data['input'];
        $server = $r['server'];
        $form = [];
        $type = strtolower($server['CONTENT_TYPE'] ?? '');
        if ($r['method'] === 'POST' && str_starts_with($type, 'application/x-www-form-urlencoded')) {
            parse_str($r['body'], $form);
        }
        $request = Request::create($r['uri'], $r['method'], $form, [], [], $server, $r['body']);
        $_SERVER = $server;
        $_GET = $request->query->all();
        $_POST = $form;
        $_COOKIE = $_FILES = $_SESSION = [];
        $_REQUEST = array_merge($_GET, $_POST);
        return [$request, $context];
    }

    public function respond(RequestContext $context, OctaneResponse $response): void
    {
        $res = $response->response;
        $body = $res->getContent();
        if (!is_string($body)) {
            // No silent conversion of binary-file / streaming responses.
            throw new RuntimeException('Unsupported non-buffered response');
        }
        $headers = [];
        foreach ($res->headers->allPreserveCaseWithoutCookies() as $name => $values) {
            foreach ($values as $value) {
                $headers[] = $name.': '.$value;
            }
        }
        if ($res->headers->getCookies() !== []) {
            throw new RuntimeException('Cookie responses not supported in this prototype');
        }
        $context->data['result'] = [
            'status' => $res->getStatusCode(),
            'headers' => $headers,
            'body' => ($response->outputBuffer ?? '').$body,
        ];
    }

    public function error(Throwable $e, Application $app, Request $request, RequestContext $context): void
    {
        // Error details and request data must not be returned to another client.
        $this->poisoned = true;
    }

    public function stop(): void
    {
        $this->poisoned = true;
    }
}

$client = new PHrunnerOctaneClient();
$worker = new Worker(new ApplicationFactory(dirname(__DIR__)), $client);
$worker->boot();
$boot = bin2hex(random_bytes(8));
$baseServer = $_SERVER;
$baseEnv = $_ENV;
register_shutdown_function(static function () use ($worker): void {
    $worker->terminate();
});

return static function (array $input) use ($client, $worker, $boot, $baseServer, $baseEnv): array {
    if ($input['cookie'] !== '' || str_starts_with(strtolower($input['server']['CONTENT_TYPE'] ?? ''), 'multipart/')) {
        return ['status'=>501,'headers'=>['Content-Type: application/json'],'body'=>'{"error":"unsupported experimental request"}'];
    }
    $context = new RequestContext(['input'=>$input]);
    $level = ob_get_level();
    try {
        [$request, $context] = $client->marshalRequest($context);
        $worker->handle($request, $context);
        $worker->operationReleased();
        if ($client->poisoned || !isset($context->data['result'])) {
            throw new RuntimeException('PHrunner Octane worker must recycle');
        }
        $result = $context->data['result'];
        $result['headers'][] = 'X-PHrunner-Boot: '.$boot;
        return $result;
    } finally {
        try {
            // Octane does not disconnect DB by default. For this prototype,
            // release each logical PDO lease at every request boundary; Rust
            // owns physical reuse and its existing reset/rollback guarantees.
            $manager = $worker->application()->make('db');
            foreach ($manager->getConnections() as $connection) {
                try {
                    while ($connection->transactionLevel() > 0) {
                        $connection->rollBack();
                    }
                    $pdo = $connection->getRawPdo();
                    if ($pdo instanceof PDO && $pdo->inTransaction()) {
                        $pdo->rollBack();
                    }
                    $connection->flushQueryLog();
                    $connection->forgetRecordModificationState();
                } finally {
                    $connection->disconnect();
                }
            }
        } finally {
            while (ob_get_level() > $level) {
                ob_end_clean();
            }
            $_SERVER = $baseServer;
            $_ENV = $baseEnv;
            $_GET = $_POST = $_COOKIE = $_FILES = $_REQUEST = $_SESSION = [];
            header_remove();
        }
    }
};
