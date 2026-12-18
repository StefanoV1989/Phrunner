# Experimental native MySQL Fiber waiting

Port of the adapter-side proof (Tensekai/adapter-laravel commit 5ccb919) into the core. Enable PHRUNNER_NATIVE_MYSQL_FIBER_WAIT=1 with the experimental Fixed32 scheduler and pooled physical poll-read MySQL transport. No framework or CI dependency. Default is off while qualifying the feature. Classic, nested application Fibers, synchronous dispatch and cancellation unwind do not yield through this path.

The physical lease, SQL protocol cursor, and deadline remain with the suspended world. A zero-timeout readiness check returns before the PHP scheduler Fiber suspends for 2ms using its existing timer contract. Resume rechecks readiness; cancellation poisons the stream and the close path discards an uncertain connection. Existing rollback and reset protections remain.

This is a timer-based read-wait prototype, not a socket-event reactor. Partial frames, writes, connection establishment, and reset may still block. The core gate compares one owner with and without the feature and retains the existing lease/isolation checks. Wire cancellation, fragmented frames, timeouts, multi-owner and Laravel load qualification must pass before making it the default.

