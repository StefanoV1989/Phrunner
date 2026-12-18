# Tensekai core candidate profile (isekai-v1)

One source of truth for the runtime and all framework adapters. The core owns scheduling, isolation, transport, database pooling and compiler artifacts. Adapters provide neutral bootstrap, request dispatch and required application lifecycle only. Benchmarks must report the actual core commit, binary hash, SDK, profile and feature evidence.

## Current executable profile

Set `TENSEKAI_CORE_PROFILE=isekai-v1` on the experimental patched Fixed32 build with native persistent PHP and 32 contexts per owner (1–4 owners). It activates Fixed32, immutable-code accelerator and qualified native DB pools when their administrator profiles are configured. MySQL uses physical leases, batch reset, sync reset, poll read and cooperative Fiber wait. Existing admission checks still apply. Conflicting overrides are rejected. Classic is not modified. No framework or CI-only flags are required for the MySQL yield mechanism.

## Consolidation contract

| Capability | Status / reference |
| --- | --- |
| Fixed32, exclusive worlds/owner, native persistent bootstrap | Core runtime, 32 slots/owner |
| ThinLTO | Core Cargo release profile, verify actual release artifact |
| Native PostgreSQL and MySQL pools | Core, only qualified administrator profiles |
| MySQL cooperative wait | Core implementation; timer-based proof, gate pending |
| PHP and Rust PGO | Measured combined experimental gateway; port training/use pipeline to actual core binary and qualify artifacts |
| K128 tracked epoch, scanvec128, native prefix all, block256 copying | Winning experimental gateway at 49f29db; integrate with actual scheduler/restore path, not environment-only flags |
| Neutral bootstrap and service/metadata preinitialization | Scheduler bootstrap exists; framework-specific neutral services require actual admission/qualification |
| UFFD/difference restoration | Experimental; promote only after same-core safety and performance evidence |
| Other I/O | Existing explicit timer suspension; add audited native readiness hooks per transport for PostgreSQL, Redis, HTTP, future MongoDB etc. Do not suspend arbitrary foreign library calls |

The Laravel reference is CI 49793258677, commit 49f29db87435f26a18d2827725f306f4563f6fa4, reporting 35,275 RPS C64 on its experimental stateless workload. The combined build is not yet a production-equivalent artifact. K128 is the tracked restore epoch, not 128 independent slots on one owner. Do not enable failed F1/adaptive/pipeline/container candidates automatically.

A release is not accepted until the *same* core artifact passes: long isolation/dirty-union/native and Zend restoration, JIT generation, resource cleanup, native MySQL wire cancellation and fragmented read/timeout, PostgreSQL and dual DB, real Laravel/Symfony/Ariel/WordPress and pure PHP lifecycle, matched benchmarks plus resource accounting. Keep response caching and benchmark-only bypasses out. Build and verify PHP/Rust PGO on representative independent training workloads, never report PGO from flags alone. Make core-v1 the default for eligible ISEKAI only after all these gates, not before. This branch is not a production release.
