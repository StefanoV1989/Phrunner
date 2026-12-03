<?php
declare(strict_types=1);

require __DIR__ . '/../bootstrap.php';

$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
header('Content-Type: application/json');
if ($path === '/version') {
    echo json_encode(['php' => PHP_VERSION, 'zts' => (bool)PHP_ZTS, 'sapi' => PHP_SAPI, 'opcache' => function_exists('opcache_get_status') && (bool)opcache_get_status(false), 'jit' => ini_get('opcache.jit')]);
    return;
}
$body = benchmark_dispatch($path);
if ($body === null) {
    http_response_code(404);
    echo '{"ok":false}';
    return;
}
echo $body;
