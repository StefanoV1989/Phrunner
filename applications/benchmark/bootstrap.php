<?php
declare(strict_types=1);

// Deliberately small public workload, not a framework or a copy of Ariel.
// All three servers execute the same PHP dispatcher. Only the lifecycle differs.
function benchmark_routes(int $size): array
{
    $routes = [];
    for ($i = 0; $i < $size - 1; ++$i) {
        $routes['/item/' . $i] = static fn(): string => '{"ok":true}';
    }
    $routes['/item/999999'] = static fn(): string => '{"ok":true}';
    return $routes;
}

function benchmark_middleware(): array
{
    return [
        static fn(string $path, Closure $next): string => $next($path),
        static fn(string $path, Closure $next): string => $next($path),
        static fn(string $path, Closure $next): string => $next($path),
    ];
}

function benchmark_dispatch(string $path, ?array $catalogs = null, ?array $middleware = null): ?string
{
    if ($path === '/ping') {
        return '{"ok":true}';
    }
    if ($path === '/route/172/999999' || $path === '/route/5000/999999') {
        $size = $path === '/route/172/999999' ? 172 : 5000;
        $routes = $catalogs[$size] ?? benchmark_routes($size);
        return isset($routes['/item/999999']) ? $routes['/item/999999']() : null;
    }
    if ($path === '/middleware') {
        $middleware ??= benchmark_middleware();
        $next = static fn(string $path): string => '{"ok":true}';
        foreach (array_reverse($middleware) as $layer) {
            $downstream = $next;
            $next = static fn(string $path): string => $layer($path, $downstream);
        }
        return $next($path);
    }
    return null;
}
