# Initial core audit checkpoint

Source review of candidate f4ddc87 and first isolated fix. Not a completed security audit or production endorsement.

- Direct origin buffered PHP/static responses: admission ownership ends at worker completion/static read completion, unlike the corrected edge path. Slow readers may accumulate large retained responses despite bounded execution admission. This branch retains permits with owned response bytes through Hyper clone/slice lifetime and tests 12 MiB PHP/static responses with one slot, rejection while slow reader holds it, recovery after disconnect/full read. Validation pending. Does not bound total RSS; aggregate origin budget, stream-tail ownership, and connection/header/write timeouts need review.
- Trusted application paths: configured nested scripts checked before dispatch, root controller executes by pathname. Race-safe execution against mutable/symlinked deploy trees is not independently established; require trusted trees and OS separation. Review both classic and persistent modes.
- Native libpq: reset, exact profile and failure recovery passed #50. Review cancellation handles, client callbacks/options, stale credentials, persistent PHP resource retention, driver entrypoints and dynamic extensions.
- Edge: validated buffer admission in #47; review HTTP parser/forwarding policy, socket/header limits, TLS lifecycle and public ingress readiness.
- Cache remains unimplemented and default-off. Audit policy before public exposure. Never substitute cached responses in PHP/DB benchmarks.

Keep loopback/trusted deployment restrictions and do not promote a stable release solely on green CI.
