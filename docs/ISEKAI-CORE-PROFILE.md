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
| PHP and Rust PGO | Core build pipeline implemented in scripts/isekai-core-pgo.sh; CI must qualify the generated artifact |
| K128 tracked epoch, scanvec128, native prefix all, block256 copying | Winning experimental gateway at 49f29db; integrate with actual scheduler/restore path, not environment-only flags |
| Neutral bootstrap and service/metadata preinitialization | Scheduler bootstrap exists; framework-specific neutral services require actual admission/qualification |
| UFFD/difference restoration | Experimental; promote only after same-core safety and performance evidence |
| Other I/O | Existing explicit timer suspension; add audited native readiness hooks per transport for PostgreSQL, Redis, HTTP, future MongoDB etc. Do not suspend arbitrary foreign library calls |

The Laravel reference is CI 49793258677, commit 49f29db87435f26a18d2827725f306f4563f6fa4, reporting 35,275 RPS C64 on its experimental stateless workload. The combined build is not yet a production-equivalent artifact. K128 is the tracked restore epoch, not 128 independent slots on one owner. Do not enable failed F1/adaptive/pipeline/container candidates automatically.

A release is not accepted until the *same* core artifact passes: long isolation/dirty-union/native and Zend restoration, JIT generation, resource cleanup, native MySQL wire cancellation and fragmented read/timeout, PostgreSQL and dual DB, real Laravel/Symfony/Ariel/WordPress and pure PHP lifecycle, matched benchmarks plus resource accounting. Keep response caching and benchmark-only bypasses out. Build and verify PHP/Rust PGO on representative independent training workloads, never report PGO from flags alone. Make core-v1 the default for eligible ISEKAI only after all these gates, not before. This branch is not a production release.


## One build, parallel qualification

The consolidated workflow builds the actual patched `phrunner` executable with the Fixed32 feature, GCC PHP PGO and Rust ThinLTO + LLVM PGO. It trains Classic and ISEKAI paths, requires nonempty compiler profiles and checks held-out requests before publishing the binary and PHP CLI. Each independent isolation, MySQL wire wait, PostgreSQL, dual DB, Laravel and Symfony gate verifies the same SHA and binary hashes. The non-PGO MySQL comparison workflow runs independently. These are candidate qualification runs, not release certificates.

The regular Fixed32 dispatch loop now limits the amount of new work between readiness checks even outside adaptive mode, to prevent a saturated ready queue from indefinitely delaying suspended Fibers. This is not a replacement for event-driven socket readiness.

K128 tracked epochs and UFFD are still not implemented in this runtime; do not copy the gateway environment flags and claim snapshot restoration. PostgreSQL is still synchronous. No production default changes until the full isolation and performance contract passes.
