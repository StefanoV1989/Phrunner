# Current verified status

- [v0.3 CI 47487105802](https://github.com/StefanoV1989/Phrunner/actions/runs/47487105802), runtime commit fd32fc085ab57f391f1bf97ad3d71b0acfccae58: classic hot deploy, host allowlist, 4,240 concurrent lifecycle checks, TLS, classic SAPI/streaming, inline persistent callback, direct PostgreSQL PDO/pgsql, native PostgreSQL pool, MySQL native transport all passed.
- [Corrected full Laravel saturation sweep 47542384518](https://github.com/StefanoV1989/Phrunner/actions/runs/47542384518): 8/16/32 workers, C25/C50/C100, all 648 measurements and summary passed. Exact v0.3 runtime, four shared logical CPUs per job. FPM keepalive tail-latency spikes remain visible; classic FrankenPHP only, not its worker mode. README reports matched 32-worker results; the prior partial run is historical.
- [v0.4 CI 47543018616](https://github.com/StefanoV1989/Phrunner/actions/runs/47543018616), runtime commit 6e14ad76e3d905e6cf07e4ca65d8f84512c143b5: all runtime gates passed, including native isolated virtual-host routing, upstream failure handling, last-good atomic route reload, TLS, direct PostgreSQL, native PostgreSQL pool and PgBouncer PDO/pgsql session-pooling integration.
- v0.4 CI publication step was skipped. Keep runtime artifact/checksum tied to the tested commit; these documentation updates do not constitute a new binary build.

## Remaining release gates

- PostgreSQL: the separate native Rust pool is not transparently connected to PHP libpq. Optional PgBouncer is the verified pooling solution for stock PDO/pgsql; direct DSNs remain supported.
- Virtual hosts: separate worker services managed by systemd; no integrated supervisor, public ingress, streaming through the buffered edge, WebSocket or automatic certificate provisioning.
- Security: final audit is not complete. Preliminary source review of the v0.4 edge identifies a resource-bound review item: the admission permit is scoped to the handler, while a buffered response can outlive that handler during transmission to a slow client. Verify end-to-end memory/admission bounds under slow clients and high configured limits before promotion. Also review header and framing behavior, proxy trust, tenant OS isolation, TLS, native PHP/C boundaries, database cleanup and persistent application state.
- Continue using trusted loopback deployments only. No production-ready or security certification claim. Do not promote a stable release solely on green CI.
