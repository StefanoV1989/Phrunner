# Current verified status — 2026-12-05

Latest verified runtime: 9a82927e, [green CI 47449202433](https://github.com/StefanoV1989/Phrunner/actions/runs/47449202433). TCP_NODELAY, classic SAPI, native MySQL regressions, explicit persistent callback, worker-local FFI scratch and sampled profiling passed. Latest public standard Laravel with tracing JIT: [green run 47456557442](https://github.com/StefanoV1989/Phrunner/actions/runs/47456557442); see README for results.

Release candidate adds TOML persistent opt-in, direct PostgreSQL integration test, benchmark sources and systemd example. It is not yet validated by CI. No changes to Ariel and no private code. Remaining gates: native PostgreSQL transport/registry; persistent session/upload/streaming and arbitrary singleton cleanup, timeout/memory/long-duration multi-worker tests, public network security, TLS, vhosts and config reload. Default remains loopback only. No production readiness claim. Do not promote candidate until green and do not delete historical branches or benchmark provenance.

The next candidate introduces native inline callback registration plus a portable fallback, preserving the same public index.php. Earlier candidate PostgreSQL integration gate passed in run 47462285660. Final candidate validation is pending; benchmarks are historical separate-adapter measurements.

Publication is gated by the full candidate CI: only a successful push run on release/v0.1-candidate may fast-forward main and publish v0.1.0-rc.1 as a prerelease with verified checksum. No forced updates or overwritten releases. This is not an assertion that publication has already occurred.

## v0.2 candidate
Native direct TLS configuration with HTTPS metadata, native PostgreSQL exclusive session pool and isolation tests, plus classic hot deployment documentation. All are pending candidate CI. No transparent PostgreSQL PDO adapter or native multi-domain routing yet. No changes to the published v0.1 release/tag. Do not promote until gates pass.
