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

The release candidate CI starts disposable PostgreSQL and checks extension presence, PDO native prepared CRUD, pg_query_params, abandoned transaction rollback, session-variable isolation and concurrent requests. Results are pending until the candidate job succeeds. No Rust-native PostgreSQL driver or transparent in-process PostgreSQL pooling is implemented. An external PgBouncer service can be used with standard libpq DSNs; choose pooling mode compatible with application transactions/prepared statements, and validate it separately. Do not claim equivalent PostgreSQL speed gains from MySQL benchmarks.

## v0.2 native Rust session pool (candidate)

`src/postgres.rs` adds a bounded, exclusive lease API, numeric loopback-only connection target, separate ROLLBACK and DISCARD ALL before returning a healthy lease, and mandatory disposal on dropped/uncertain leases. The CI regression covers backend PID reuse, temporary tables, prepared statements, advisory locks, failed transactions, checkout deadline, and concurrent requests. This is an internal native service, **not connected to PDO_PGSQL or libpq**; existing PHP applications still use standard direct PDO. Protocol integration requires its own correctness/security gate. No performance or production claim until tested.
