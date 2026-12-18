# ISEKAI native readiness and K128 qualification

This branch builds on the consolidated Fixed32 / PGO candidate. The
independent native-FD and K128 gates run in parallel; the earlier PGO build
is not cancelled. Promotion requires re-running the consolidated PGO gates
on the final combined commit.

## Native readiness

The native driver API in `native/isekai_wait.h` permits a qualified
scheduler-owned PHP Fiber to suspend on a trusted nonblocking descriptor,
for read or write readiness, with a bounded deadline. The owner consumes
the descriptor before dispatching another slot. The Tokio broker receives
only an owned duplicate and a slot/generation/ticket; it never touches Zend.
Disconnect cancels and joins the watcher before throwing into that Fiber;
timeout/error resumes the qualified driver with false. Existing explicit
timer suspension retains its original behavior.

MySQL's native physical-wire path now uses this API rather than repeated
2ms timers when the initial response has no buffered data. A failed wait
poisons the lease, preventing it from re-entering the pool. The gate tests
completion order, cancellation during an actual SQL operation, physical
lease replacement and normal isolation. A broker test covers writable
FDs, stale tickets, cancellation and deadlines.

This is a native driver API, not a universal interception of arbitrary PHP
blocking calls. PostgreSQL, Redis, HTTP and future MongoDB drivers must use
validated nonblocking protocol state machines before calling the API.
Partial MySQL frames, writes, pool connection creation and reset can still
block and must be handled by subsequent protocol-specific integrations.

## K128 differential restoration

`native/isekai_epoch.c` is the reusable core-native byte-region tracker:
sealed immutable baseline, isolated ownership, UFFD-WP_ASYNC, PAGEMAP_SCAN,
128-range fast scan with full-vector retry, non-shrinking dirty union,
exact copies, discard of post-bootstrap growth, K128 rearm and full
verification at every boundary plus deterministic independent sampling.
Any interrupted/invalid scan or restore poisons the tracker. No silent
fallback to ordinary resident state. The public core build compiles the primitive; the optional HTTP candidate described below invokes it.

The separate byte-arena gate runs 4 owners × 32 independently owned
regions, 257 restores each, and checks the cross-owner rejection and scan
overflow path. The private-Zend-heap gate uses the same implementation
inside the existing real Zend snapshot harness, retaining native prefix,
TSRM/GC/INI/map restoration and independent full checks. It exercises 32
worlds on one owner and 4 worlds per owner on four owners.

The default Fixed32 HTTP path still uses ordinary Zend heaps and logical
restore. Arbitrary heap-page rewind would invalidate native pointers and
resources. The optional candidate owns its private allocator; promotion
requires actual HTTP lifecycle, cancellation, JIT and isolation gates. Do not enable these paths from adapters or report K128 as deployed
merely because the primitive compiles.

## Actual HTTP candidate

The HTTP bridge now owns a `pr_zend_epoch` for each Fixed32 warm slot when
the explicitly qualified `TENSEKAI_HTTP_K128=1` candidate is requested with
`isekai-v1` and the private-heap SDK. It arms the private allocator BEFORE
detached TSRM construction, seals the neutral native bootstrap (including
the three native symbol tables, TSRM, GC, map table and INI pointer
contract), and invokes K128 after the ordinary native HTTP cleanup and
resource checks, before publishing the response. It never restores a
suspended Fiber, a different owner's heap, or a partially restored world.
On a failed native restore preflight the candidate fails closed. Recycled
worlds unseal the prefix before PHP shutdown and destroy their mapping only
after detached TSRM destruction. Ordinary SDKs reject the candidate.
The previous logical restoration remains mandatory; do not claim the
experimental gateway's speed until the actual HTTP artifact is measured.

The PHP symbol-prefix registry now holds 96 disjoint regions per owner
(three per Fixed32 world), instead of the old four-world capacity of 12.
The two Zend tests share the same newly built patched SDK. The actual HTTP
qualification demands K128 rearms from all 32 real HTTP worlds alongside
the original response, isolation, JIT, and deployment generation checks.

This is an unqualified candidate, not the default. In particular the
private heap plus external native state contract needs verification on the
real framework and database lifecycle, including disconnect and cleanup on
failure. Do not promote it or enable it in the PGO artifact until that
qualification passes. The prior consolidated PGO artifact and native FD
path have independently passed; neither result certifies the combined
K128 HTTP candidate.
