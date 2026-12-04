# PHrunner performance direction — experimental, not implemented

Goal: compete with persistent native frameworks on real application workloads without forcing users to rewrite their PHP code. An HTTP/PDO optimization alone cannot meet that target if every request repeats framework initialization.

Current classic SAPI deliberately calls php_request_startup(), php_execute_script(), php_request_shutdown() per request. OPcache retains compiled opcodes, not mutable userland objects. Do not skip Zend shutdown or retain arbitrary request-allocated zvals across that boundary.

## Gates
1. Fix streaming TCP_NODELAY and retain exact HTTP semantics (early SSE, shutdown output, truncation, disconnect, keepalive). Measure on the same runner.
2. Same runner historical PDO controls, immutable code/OPcache and verified MySQL pool; compare both full CPU allocation and constrained CPU. Keep body correctness gates.
3. Compare vanilla Laravel classic, Octane/FrankenPHP worker, Workerman and PHrunner classic with matched CPU, routes and endpoints. Rust is a target, not assumed equivalent execution.
4. Prototype persistent application mode in isolated workers with a documented lifecycle contract. Bootstrap once per worker; per-request request/response/headers/body/cookies/auth/context/transactions cleared; scoped services reset; bound memory and recycle workers. Fatal or unknown cleanup means replace worker, not reuse contaminated state.
5. Automatic detection only for verified supported adapters (e.g. installed Octane integration or a tested Ariel adapter, no private Ariel code in public). Existing compatible app: no source edits or custom entrypoint by user if adapter can be safely supplied by runtime. For unsupported PHP, classic must remain default fallback. Explicit observability of selected mode; never silently claim persistence. No arbitrary PHP graph snapshot/COW without evidence that Zend allocator, extensions, resources and lifecycle are safe.
6. Gate persistence with cross-request authentication/session/tenant isolation, concurrent requests, uploads, shutdown handlers, exceptions, rollback, memory soak and identical endpoint results before performance or production claims.

A persistent mode does not mean all controllers/models automatically reset. Workerman requires its application to implement cleanup; Octane provides a lifecycle. The automatic default can select only proven compatible modes. No public release claim until meaningful measured gains and safety gates.
