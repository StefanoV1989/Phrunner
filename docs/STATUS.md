# Current verified status

- [v0.3 CI 47487105802](https://github.com/StefanoV1989/Phrunner/actions/runs/47487105802), runtime commit fd32fc085ab57f391f1bf97ad3d71b0acfccae58: classic hot deploy, host allowlist, 4,240 concurrent lifecycle checks, TLS, classic SAPI/streaming, inline persistent callback, direct PostgreSQL PDO/pgsql, native PostgreSQL pool, MySQL native transport all passed.
- [32-worker public Laravel job](https://github.com/StefanoV1989/Phrunner/actions/runs/47529647811/job/145703746491) passed all 216 measurements. The 8/16-worker FPM keepalive arms timed out in post-load validation; full sweep is being corrected. README labels this completed subset and preserves provenance.
- v0.2.0-rc.1 is published. v0.3 publication requires exact verified runtime artifact and checksum.

Remaining scope: transparent PostgreSQL PDO/libpq integration, native multi-domain routing/supervisor and live reload, arbitrary persistent application isolation and public-network security review. Trusted loopback only; no production-ready guarantee.
