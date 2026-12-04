<?php
namespace App\Http\Middleware;
use Closure;
use Illuminate\Http\Request;
class BenchPass {
    public function handle(Request $request, Closure $next, string $n) { return $next($request); }
}
