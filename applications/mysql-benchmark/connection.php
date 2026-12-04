<?php
declare(strict_types=1);

// Dedicated disposable benchmark only. No real application dependencies.
function bench_db(): PDO
{
    $dsn = getenv('PHRUNNER_BENCH_DSN');
    $user = getenv('PHRUNNER_BENCH_USER');
    $password = getenv('PHRUNNER_BENCH_PASSWORD');
    if ($dsn === false || $user === false || $password === false) {
        throw new RuntimeException('Benchmark DB configuration missing');
    }
    return new PDO($dsn, $user, $password, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_EMULATE_PREPARES => false,
        PDO::ATTR_STRINGIFY_FETCHES => false,
        PDO::ATTR_PERSISTENT => getenv('PHRUNNER_BENCH_PERSISTENT') === '1',
    ]);
}
