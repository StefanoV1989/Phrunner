# PostgreSQL support

PHrunner's embedded PHP build already enables `--with-pdo-pgsql --with-pgsql` and links libpq. No extra PHP extension installation is needed on that build; the OS must supply the appropriate libpq shared library (Ubuntu: libpq5).

```php
$pdo = new PDO(
    'pgsql:host=127.0.0.1;port=5432;dbname=myapp;sslmode=require',
    getenv('DB_USERNAME'),
    getenv('DB_PASSWORD'),
    [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_EMULATE_PREPARES => false]
);
```

For remote deployments use certificate verification (`sslmode=verify-full` and trusted CA), not just encryption. Standard PostgreSQL access is direct libpq, not the PHrunner MySQL transport. Do not set MySQL interception variables to enable PostgreSQL.

The release candidate CI starts disposable PostgreSQL and checks extension presence, PDO native prepared CRUD, pg_query_params, abandoned transaction rollback, session-variable isolation and concurrent requests. These integration tests passed in v0.3 CI 47487105802. The internal native Rust pool is implemented; transparent PDO integration is not. An external PgBouncer service can be used with standard libpq DSNs; choose pooling mode compatible with application transactions/prepared statements, and validate it separately. Do not claim equivalent PostgreSQL speed gains from MySQL benchmarks.

## Native Rust session pool

`src/postgres.rs` adds a bounded, exclusive lease API, numeric loopback-only connection target, separate ROLLBACK and DISCARD ALL before returning a healthy lease, and mandatory disposal on dropped/uncertain leases. The CI regression covers backend PID reuse, temporary tables, prepared statements, advisory locks, failed transactions, checkout deadline, and concurrent requests. This is an internal native service, **not connected to PDO_PGSQL or libpq**; existing PHP applications still use standard direct PDO. Protocol integration requires its own correctness/security gate. The native pool regression passed in v0.3 CI 47487105802; no transparent PDO performance or production claim.

## Application-accessible session pooling (v0.4 candidate)

Use [deployment/pgbouncer.ini.example](../deployment/pgbouncer.ini.example) with a separately installed PgBouncer, a dedicated PostgreSQL account, protected auth file (readable only by the pooler), and a private loopback listener. Store real credentials outside the repository. Change the application DSN port to 6432 (Laravel DB_PORT=6432); standard PDO and pgsql drivers stay unchanged. The candidate CI exercises actual pooled backend reuse, abandoned transaction rollback, temporary tables, prepared statements, advisory locks, wrong-password rejection and concurrency through embedded PHP. Session pooling preserves session semantics until disconnect; do not use persistent PDO client connections if you expect release at each PHP request. This is external PgBouncer, not an in-process Rust/libpq adapter. No private DB or credentials are used. See https://www.pgbouncer.org/config for authentication and deployment options. Avoid cross-tenant credential sharing and validate TLS separately for non-loopback DB links.
