# MySQL transparent pool — design and acceptance gate

The native mysql_async pool exists, but a Rust MySQL client is not a MySQL server. Do not label the manager a transparent proxy until an authenticated PDO connection can use it.

## Safe first protocol milestone
- Scope: one explicitly configured logical endpoint/database/user per pool; loopback or permission-restricted Unix socket, never wildcard by default. Authentication mandatory. Upstream credentials from restricted configuration, not embedded or copied into PHP server variables; no plaintext logging. Remote upstream must use verified TLS; local disposable CI is the only non-TLS test exception.
- Prefer a maintained MySQL server protocol implementation (evaluate opensrv-mysql and alternatives). Audit handshake, auth plugin, capability flags, session status, packet size, limits, binary protocol, multi-result framing and error forwarding. Do not ship a fake listener or fallback that silently discards unsupported commands.
- Acquire one backend lease per authenticated frontend session, retain until disconnect. Prepared statements and server-assigned IDs, transaction and savepoint state, charset, last insert ID, user variables and temporary tables stay on that lease. Return only after mandatory reset; discard when outcome uncertain. This is session pooling, NOT per-query multiplexing. PHP PDO may connect/disconnect each HTTP request and reuse physical upstream connections.
- Preserve native prepares (PDO::ATTR_EMULATE_PREPARES=false), affected rows, insert ID, NULL, binary data, signed/unsigned values, decimal, column names and metadata, SQLSTATE, transaction status and result-set boundaries. Unsupported capabilities must not be advertised; unsupported commands return explicit errors or close safely. Never interpolate parameters or retry uncertain writes.
- Keep parser, connection limits, timeouts, admission, packet caps, graceful drain, auth/transport, pool metrics and application benchmarks separately testable. No exposure until actual PDO tests pass.
- Potential design risk: server shim libraries may not preserve all status flags, prepared statement metadata or multiple results. Verify API and upstream maintenance before selecting; if not sufficient, use protocol-level backend transport rather than pretending equivalence. This is a production release blocker.
- Postgres after MySQL benchmark, not before. Optional native PDO bridge/runtime_once later only if measurements justify it.

## Measurement
Current direct fixture benchmarks PHrunner + PDO/MySQL without proxy, with optional PDO persistent mode as an internal control. The exact same app, MySQL dataset, SQL and response body will run through the proxy by changing configuration only. Record direct and pooled latency/throughput, upstream connection IDs, connection counts, CPU/RSS, failed requests and session reset overhead. No public third-party runtime comparison.

## Release requirements
Real mysqlnd clients, native prepared CRUD, multiple statements/results if advertised, errors including duplicate key, explicit transaction/rollback/savepoint, disconnect with open transaction, session variables and temporary tables, concurrency, malicious/malformed packets, wrong credentials, oversized packets, backend disconnect mid-write, pool exhaustion, timeouts, graceful shutdown, fuzzing and dependency review. Until passed, experimental only.
