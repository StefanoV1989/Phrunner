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
fallback to ordinary resident state. The public core build compiles the
primitive but the normal runtime does not yet invoke it.

The separate byte-arena gate runs 4 owners × 32 independently owned
regions, 257 restores each, and checks the cross-owner rejection and scan
overflow path. The private-Zend-heap gate uses the same implementation
inside the existing real Zend snapshot harness, retaining native prefix,
TSRM/GC/INI/map restoration and independent full checks. It exercises 32
worlds on one owner and 4 worlds per owner on four owners.

This is not a claim that the current Fixed32 HTTP path has switched to
snapshot restore. That path currently uses ordinary Zend heaps and logical
restore; arbitrary heap-page rewind would invalidate native pointers and
resources. Before enabling K128 there, the owner must adopt the private
allocator at world creation, define neutral snapshot and resource lifetime
boundaries for all admitted extensions (including DB pools and Fibers),
and pass the actual HTTP lifecycle, cancellation, JIT, and isolation
gates. Do not enable these paths from adapters or report K128 as deployed
merely because the primitive compiles.
