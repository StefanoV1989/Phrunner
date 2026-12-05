# Standard Laravel / PHrunner direct persistent experiment

Ordinary Laravel installation, no Octane package, no changed vendor/core code.
All PHP arms use the same app and lockfile. The adapter boots the ordinary
Laravel kernel once and handles/terminates each request using that same kernel.
Its cleanup is deliberately limited to the stateless benchmark fixture; it
does not establish isolation for arbitrary singleton state, native PHP
sessions, cookies, uploads, streaming, or user applications. The isolation
probe must pass before throughput is measured; exact response validation and
native physical pool accounting remain mandatory.

All PHP arms enable OPcache tracing JIT with a 64 MiB buffer and verify it is
actually enabled/on via a separate non-timed HTTP endpoint. Rust uses the
unchanged synthetic matching benchmark. 5,000 total fixture routes including
diagnostics, same four logical CPUs and two alternating rounds. Older Octane
results are historical and should not be treated as a same-run comparator.

Candidate artifact: 47449202433, 9a82927edbed3d7400b27dcb2694b71d5b11b38d;
binary and ini SHA-256 checked before the disposable benchmark ini is edited.
No private code or private CI.
