<?php
declare(strict_types=1);

use Tensekai\Runtime;

if (parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) === '/plain') {
    header('Content-Type: text/plain');
    echo 'unregistered';
    return;
}
require __DIR__.'/../src/Runtime.php';
$GLOBALS['bootstrap_count'] = 0;

$handle = static function (object $app, string $method, string $uri, string $body, array $headers): array {
    if ($method !== 'POST' || !in_array(['X-RUNTIME-MODE', 'isekai'], $headers, true)) {
        throw new LogicException('Unexpected method or missing fixture header');
    }
    $token = json_decode($body, true, 512, JSON_THROW_ON_ERROR)['token'];
    file_put_contents(getenv('TENSEKAI_PORTABLE_TEST_JOURNAL'), $token."\n", FILE_APPEND | LOCK_EX);
    if ($uri === '/fail') {
        throw new DomainException('Fixture failed after writing once');
    }
    return [201, [['Content-Type', 'application/json']], json_encode(
        [$app->value, $token, $GLOBALS['bootstrap_count']],
        JSON_THROW_ON_ERROR
    )];
};

if ($_SERVER['REQUEST_URI'] === '/split') {
    $app = require __DIR__.'/bootstrap.php';
    Runtime::request(static fn (...$args) => $handle($app, ...$args));
    return;
}
Runtime::run(
    static function (): object {
        ++$GLOBALS['bootstrap_count'];
        return (object)['value' => 'fixture'];
    },
    $handle
);
