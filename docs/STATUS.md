# Current status (2026-12-03)

- Roadmap agreed and committed.
- P0 implementation: source for Rust/Tokio HTTP server, dedicated Zend ZTS threads, native C SAPI bridge, PHP lifecycle, public demo, build scripts, smoke and uncached benchmark harness committed. CI validation pending.
- No verified benchmark numbers or production-ready binary at the time of authoring.
- Next: inspect Actions, fix actual build/runtime failures without changing architecture, then record artifact and measured results. Prioritize verified full request lifecycle and isolation before performance work.
- Remaining: full PHP SAPI compatibility, DB/Redis/Memcached pooling, comparative benchmarks, release matrix, optional native bootstrap cache.
