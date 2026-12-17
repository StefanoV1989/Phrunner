# Automatic entrypoint admission: next integration gate

Scope: production gateway integration on the experiment branch. This is a checkpoint and implementation contract, not an enabled feature.

## Evidence to preserve

- [Portable facade](https://github.com/StefanoV1989/Phrunner/actions/runs/49944678647): split and combined requests, unregistered PHP and exactly-once effects across failures.
- [Native reference](https://github.com/StefanoV1989/Phrunner/actions/runs/49945184338): same-satellite Classic fallback for included facade, automatic legacy reuse only for the supported declaration-only shape, generation eviction, no replay.
- [Redirect qualification](https://github.com/StefanoV1989/Phrunner/actions/runs/49946393815), source `dd56332`, [logs](https://github.com/StefanoV1989/Phrunner/actions/runs/49946393815/artifacts/17067237725): a 302 does not establish legacy eligibility; a subsequent buffered 2xx can; each POST has one recorded effect. Both fixtures passed with restored PHP SDK and Rust caches.

## Two different runtime paths

`src/main.rs::execute` selects the existing legacy automatic route through `pr_auto_execute`; its resident dispatch uses `pr_native_http_execute`. The Fixed32 worker and the experimental Tensei gateway are separate. The legacy proof is not a Tensei qualification and must not be reused as one, even if the entrypoint and generation are identical. Merely including the facade or detecting native PHP functions does not admit an entrypoint.

## Verified policy checkpoint

[CI 49947419043](https://github.com/StefanoV1989/Phrunner/actions/runs/49947419043), source `a645e80`: three standalone Rust tests passed. Both lifecycle observation and qualified Tensei evidence must match the canonical entrypoint, application, generation, runtime and dependencies. Legacy resident evidence, missing evidence and a forced Classic policy select Classic. This is a pure pre-dispatch decision: neither the gateway nor the snapshot engine issues or consumes the new evidence yet.

## Verified Classic discovery checkpoint

[Native gate 49947875899](https://github.com/StefanoV1989/Phrunner/actions/runs/49947875899) and [portable gate 49947875910](https://github.com/StefanoV1989/Phrunner/actions/runs/49947875910) passed on source `2be0d1c`. When the pre-existing experimental Classic discovery context is active, the facade uses the real native two-call boundary without promoting the entrypoint. The mixed fixture saw two split observations, two different boot identities, and exactly one effect per POST. A userland-disguised probe was ignored in ordinary PHP. [Gateway FFI gate 49949422806](https://github.com/StefanoV1989/Phrunner/actions/runs/49949422806) passed on `a6bb10a`: Rust received the per-call observation, and the gate retained Classic fallback, one write per POST, and the legacy comparator. The gateway rejects observations if the deployment generation changed during dispatch; no live PHP state is retained and no snapshot routing is enabled. [Experimental sealed snapshot gate 49949898863](https://github.com/StefanoV1989/Phrunner/actions/runs/49949898863) passed on `da275e3` with the cached PHP SDK ([artifact](https://github.com/StefanoV1989/Phrunner/actions/runs/49949898863/artifacts/17069691770)). Three valid requests shared one sealed fixture bootstrap, each restored the same static counter and performed exactly one external write; three unqualified engine modes were refused before bootstrap. This is the experimental gateway, not release activation.

## Verified restricted snapshot route

[CI 49950810342](https://github.com/StefanoV1989/Phrunner/actions/runs/49950810342) passed on `3e10af5`. In the CI-only snapshot gateway, every owner attests verified initialization before the listener opens. Near matches, other methods, query variants and the spoofed ISEKAI header did not reach the fixture handler. Exact mounted POST requests retained their one-write semantics.

The next bridge candidate runs the unmodified release gateway and the strict snapshot worker on separate loopback endpoints within one CI job. The test uses an existing explicit reverse-proxy mount, with neighboring Classic PHP entrypoints, to qualify transport and no silent Classic fallback when the worker is unavailable. [Bridge CI 49951936335](https://github.com/StefanoV1989/Phrunner/actions/runs/49951936335) passed on `81279a6` ([artifact](https://github.com/StefanoV1989/Phrunner/actions/runs/49951936335/artifacts/17070915357)). It isolates libpq for the snapshot process rather than changing the release gateway ABI. Next candidate enables the mount only after a successful observed Classic POST in the currently qualified fixture generation, declines forged headers, and invalidates qualification at deploy change. The worker is still provisioned by the trusted CI harness; the feature is absent from normal builds and is not a deployment recommendation.

## Verified fixture; switch the trigger to the file observer

[CI 49952651253](https://github.com/StefanoV1989/Phrunner/actions/runs/49952651253) passed on `09a0c99`: experimental Classic discovery transitioned subsequent requests into the qualified fixture; loss of the worker did not replay the write, and deploy invalidation stopped use of the old generation. This is retained only as control evidence. The controlling owner clarification is **startup, file/deploy event, then cached per-generation routing**. A configured/approved entrypoint whose supported two-call adapter is already qualified can use ISEKAI on its very first live request. Removing it or losing qualification selects Classic for new requests. The observer already detects changes and fences generation; no deploy-time classifier or neutral snapshot publisher is implemented by this documentation change.

## Boundary to implement next

1. Model dispatch eligibility separately from execution. An explicit runtime-owned qualification belongs to a canonical entrypoint, application/security boundary, deployment generation, PHP build/configuration, and validated adapter profile. Qualify the complete dependency identity before dispatch; on a mismatch, retire the old qualification. Never use a request header or userland function name as evidence.
2. Startup and approved deploy/file-observer events, never a live HTTP request, trigger lifecycle declaration analysis. Resolve approved entrypoints and bounded dependencies without executing PHP application code. Cache the result by entrypoint and generation. An unsupported or conditional declaration remains Classic. The experimental first-Classic-request observation is not the release admission trigger.
3. Create a separate neutral bootstrap only from a validated, side-effect-safe plan, tied to the current qualification. Do not re-run an arbitrary first request or replay userland bootstrap to find out whether it is safe. Keep mutable dependency and first-use state within its qualified owner; activation requires the real snapshot/restore engine, not legacy resident dispatch.
4. At the dispatch boundary, decline before side effects if no current qualified plan exists. If a handler has already been dispatched, do not fall back by replaying it. On uncertain cleanup retire the context and report the failure.
5. Prove isolation and parity before timing: interleave two registering entrypoints and an ordinary script in one satellite; cover split includes, dependency replacement, conditional registration and a barrier around generation change. Assert actual selected mode, boot identity, one external effect per successful POST, no unexpected write on failure and no cross-entrypoint state. A test that only sees a 2xx or a legacy marker does not qualify ISEKAI.

Keep the existing guard and public defaults unchanged until the independent gate passes. This progression does not require per-entrypoint Madosho flags for the final user-facing contract.
