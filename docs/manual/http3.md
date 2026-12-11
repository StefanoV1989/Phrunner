# HTTP/3 and QUIC — implementation in progress

[Manual index](README.md)

HTTP/3 is optional and will reuse the existing request pipeline, not a second PHP or static implementation. HTTP/1.1 and HTTP/2 TCP/TLS fallback must remain intact. No public HTTP/3 option or advertisement is available in batch A.

Transport foundation: Quinn 0.11.12, h3 0.0.8, h3-quinn 0.0.10; existing rustls certificate resolver with ALPN h3, TLS 1.3 QUIC configuration, early data and TLS tickets disabled, address validation via Retry, migration disabled, bounded stream/connection windows. Candidate internal limits: 128 connections, 32 bidirectional streams per connection, idle 30s, 32KiB field section, bounded config ranges. Actual connection admission and timeout handling are not connected yet. No UDP socket is opened by normal server startup. Unit tests for bounds and loopback-only helper. No CI requested until grouped gate.

## Implementation order

1. QUIC transport and standalone loopback HTTP/3 adapter: stream requests/responses through existing authorization, PHP, static, private delivery, limits and telemetry; correctly represent authority/scheme/protocol. Reject malformed framing, unsupported extended CONNECT, unsafe early data, and preserve HTTP fallback.
2. Bounded handshake, connection and request admission, request-body backpressure, timeouts, cancellation and graceful shutdown; real HTTP/3 client fixture (not HTTP/2 fallback).
3. Managed public UDP: keep TLS keys and PHP in isolated satellites; supervisor owns public UDP ingress and maps datagrams by QUIC connection identity, with explicit collision/unknown/migration policy. Evaluate shared-port SNI initial routing using maintained QUIC implementation versus dedicated per-site endpoint as initial supported topology. No assumption TCP descriptor handoff works for QUIC; no shared SO_REUSEPORT socket without correct connection affinity. Hot deploy and TLS renew behavior tested before claiming managed support.
4. Alt-Svc only for healthy configured HTTPS sites; disable advertisement or clear it when unavailable, preserve H1/H2, validate SNI/authority and cross-site isolation. No public advertisement before readiness.
5. Real client tests: static, PHP GET/POST, protected files/range, access rules, proxy/SSE, limits, malformed/denied requests, TLS rotation and multi-site UDP. HTTP/3 WebSocket extended CONNECT and WebTransport not enabled in initial implementation; document fallback rather than pretend support.
6. Closing full regression and original fixed-baseline paired benchmark; separate enabled-H3 throughput/resource tests; consolidated manual after green. No production claim.

## Batch B — standalone candidate

Optional worker `[server.http3]` table (absent by default), TLS certificate/key and explicit DNS server.hosts required. Uses same loopback IP/port over UDP; TCP HTTPS stays available. Managed/public handoff explicitly rejected until supervisor integration. Keys: max_connections 1–4096 default128, max_streams 1–128 default32, idle_seconds 5–120 default30, max_header_bytes 4096–65536 default32768. Bound handshake and request-header resolution to 5s, request body 15s, individual response writes 30s. Share optional access.connections admission with TCP; no spoofed peer identity, SNI and authority must agree. Existing PHP SERVER_PROTOCOL=HTTP/3.0. Max request body 8MiB, eight concurrent buffered body permits retained in Bytes owner (up to 64MiB logical payload, not RSS); response frames streamed with QUIC backpressure. Request trailers and CONNECT unsupported; no Alt-Svc yet. QUIC endpoint closes when TCP serving scope exits; proper GOAWAY/draining and immediate cancellation are future batches. This is source-only candidate, not compiled or verified. Buffered uploads intentionally limit H3 proxy bodies until streaming-request work; do not claim parity for that yet.

Example (append to existing standalone TLS config):

```toml
[server.http3]
max_connections = 128
max_streams = 32
idle_seconds = 30
max_header_bytes = 32768
```

## Batch C — independent client fixture and TCP advertisement (candidate)

TCP HTTPS router gains an Alt-Svc layer only when standalone UDP endpoint initialization succeeds: h3=":PORT"; ma=60 on successful responses, otherwise unchanged TCP path. Disabled sites acquire no middleware. Cached hints expire after 60 seconds; browser fallback remains TCP. Reject invalid TE (only trailers permitted), connection-specific headers, duplicate or invalid Content-Length. Independent aioquic 1.3.0 fixture verifies TLS, H3 PHP protocol and peer/scheme, binary POST, static range and HEAD, direct authenticated private handoff, bound single-use Ghost URL, multiplexed requests, authority mismatch and continued TCP HTTPS. Added to final gate and one focused [http3-midpoint] workflow, no paired benchmark or master suite. Tests written, actual run pending. Managed shared-port UDP and graceful generation draining are still open; standalone advertisement is not a managed deployment claim.


### HTTP/3 midpoint retry

Run [48760094127](https://github.com/StefanoV1989/Phrunner/actions/runs/48760094127): native build and focused Rust unit tests passed; independent aioquic timed out on first request after TLS negotiation while TCP was ready. Exact server phase was not visible. Retry candidate disables optional server GREASE emissions for initial interop (peer unknown frames still accepted), initializes client H3 control streams at negotiated ALPN, reports stream resets and uses client timeout longer than server request-body timeout. Opt-in SAKER_HTTP3_TEST_TRACE=1 emits only fixed phase labels for diagnostics, no request data; disabled by default. No certificate, address-validation or application checks relaxed. Retry the same focused test suite; cause not yet proven, no full gate or benchmark.


### HTTP/3 midpoint retry — HEAD interoperability

[Run 48769824590](https://github.com/StefanoV1989/Phrunner/actions/runs/48769824590) built and passed unit tests. Independent client negotiated h3, address Retry/handshake and GET, POST, static GET completed; fourth request (HEAD) completed server-side but client closed the connection. RFC 9114 §4.1.2 allows nonzero Content-Length for responses defined as bodyless. The pinned aioquic client's generic content-length check is a likely cause. Test-only method-aware adapter exempts only HEAD streams from GET-size equality, explicitly rejects nonzero received content and retains the original exact Content-Length and empty-body assertions. All non-HEAD checks remain unchanged. Connection close errors now report the code/reason. No server changes, no security relaxation or benchmark. Actual confirmation pending focused rerun.


## HTTP/3 standalone midpoint — verified green

[805f130](https://github.com/StefanoV1989/Phrunner/commit/805f1303ba21c8aaa3c809209f59a7183b208575), [focused CI 48773550384](https://github.com/StefanoV1989/Phrunner/actions/runs/48773550384), [PHP CLI 48773550448](https://github.com/StefanoV1989/Phrunner/actions/runs/48773550448) green. SERVER_HTTP3_INGRESS_OK: independent TLS-verified aioquic client validates PHP GET/POST, static GET/HEAD/Range, direct authenticated delivery and Ghost single-use, parallel requests, wrong authority rejection and TCP fallback. HEAD fixture adaptation preserves exact advertised length and empty body. Full CI and benchmark intentionally skipped. Managed UDP, generation lifecycle and request streaming remain open; do not mark HTTP/3 macroarea closed. Next develop supervisor ingress without moving tenant TLS keys to master.


## HTTP/3 QUIC — batch D1: master routing foundation (candidate)

Added PHP-free `master/src/quic_routes.rs` for QUIC v1 invariant-header classification, exact opaque 20-byte CID registry, bounded site/generation ownership, atomic active-generation publication, draining-generation CID affinity, removal, bounded expiring original Initial affinity keyed by peer address + CID. Unknown short headers/unsupported versions/truncated headers drop without allocating routing state; unknown valid-sized v1 Initial requests classification, never guesses tenant. Cross-generation duplicate CID ownership and removal rejected. CIDs must be securely random, not a visible tenant prefix. Shared `src/quic_datagram.rs` bounded internal datagram codec preserves socket peer and bytes, rejects malformed frames, unspecified/multicast/broadcast/zero-port destinations and scoped IPv6 until pktinfo support. Unit fixtures cover old/new generation routing, independent sites, spoofed registration/removal, initial expiration and peer separation, malformed packets and codec roundtrip. This is routing/IPC framing infrastructure only, not a public UDP listener: authenticated generation channels, original Initial ClientHello reassembly/decryption and SNI selection, actual Quinn endpoint CID issuance registration, anti-amplification/egress policy, datagram relay and readiness/GOAWAY remain to wire. No tenant TLS private keys are required by these modules. No new public settings or deployment behavior; standalone path unchanged, tests not yet executed, no extra full CI/benchmark requested.


## HTTP/3 batch D2 — streaming upload and graceful drain (candidate)

Split H3 send/receive halves; prefetch at most one data frame; retain exact empty-body hint for bodyless requests; pull remaining bytes through bounded Body stream as consumer polls, with absolute 15-second upload deadline, 8 MiB cap, declared-length/trailer validation and eight body permits. PHP still buffers within its existing admission contract; proxy can consume incrementally. Cancellation stops receiving; do not claim arbitrary streaming PHP input. Added endpoint lifecycle with watch-based stop admission, H3 GOAWAY, in-flight stream drain and bounded endpoint close; same shutdown signal as TCP. Isolated generation relay can reuse start_endpoint. Uncompiled candidate; real-client streaming/cancellation/drain tests and supervisor integration remain. No full regression requested.


## HTTP/3 batch D3 — master Retry, authenticated routing CID and UDP relay (candidate)

Implement PHP-free relay with bounded ClientHello extraction (clienthello 0.2.2 QUIC v1), master-generated Quinn-proto Retry and exact token digest/peer matching before registering a peer for worker egress. Master never uses tenant TLS cert/key or accepts a TLS connection. Separate random CID and Retry keys per generation are passed only over inherited Unix datagram bootstrap; 96-bit random CID nonce with 64-bit keyed tag (no visible site/generation prefix); authenticate only against previously master-validated peer generations. Replaces unbounded per-CID registration on the actual relay; old exact-map module retained for tests. Bound partial ClientHello states, Retry records, peers, generations, packet size, per-generation egress and classification rate; expired state removed, reject arbitrary worker destinations. Initial managed profile requires concrete listen IP, QUIC v1, no migration/NAT rebinding or ECH routing; TCP fallback. Source candidate, still needs worker abstract UDP socket and supervisor lifecycle wiring, real independent managed tests, and final validation. Third-party classifier is newly introduced and requires release dependency/security review; do not claim production security yet.


## HTTP/3 batch D4 — supervisor and worker integration (candidate)

Master top-level `http3 = true` enables shared UDP on the concrete public TLS `listen` address (isolated UID/cgroup required; wildcard binding deliberately rejected until pktinfo/multi-address support). Each TLS site's optional `[server.http3]` enables only that satellite. Private inherited generation channel, bootstrap keys, reserved CLOEXEC FD, config agreement; Quinn virtual UDP socket and master Retry validation. Publish after readiness and accepted revision, retain old channel through bounded drain; disable/crash removes routing. Alt-Svc on successful actual TLS responses only, not cleartext dual ingress. No tenant TLS keys in master. Source candidate, not compiled; managed integration tests and closing gate remain.


## HTTP/3 closing candidate — acceptance and operational constraints

All main code batches are present; focused standalone test passed on earlier 805f130. Added per-satellite global 256 H3 request slots, eight streaming upload permits, opt-in limits, ACME path rejection on TLS, health/drain-aware Alt-Svc (successful actual TLS only; clear on local endpoint drain/failure; removing config bounds cached hints to 60 seconds). New independent managed acceptance: two isolated TLS satellites on the same concrete public UDP/TCP port, distinct certs and PIDs, SNI/authority isolation, source peer, in-flight old-generation request during certificate rotation, new connection verifies replacement-only certificate, unrelated host continuity, unknown SNI and disabling H3 while TCP remains available. Master unit test denies unvalidated and cross-generation egress, including expired peers. Standalone large POST fixture added. Full CI now exercises master and worker unit tests, independent standalone and managed real H3 tests, existing HTTP/PHP functional/security regressions, and original fixed paired PHP benchmark. Candidate is not verified; no production claim. Managed UDP currently QUIC v1 on one concrete IP per master, no wildcard/multi-address pktinfo, no migration/NAT rebinding, no ECH, no 0-RTT, extended CONNECT/WebTransport not supported; HTTP/1.1/2 fallback. Public UDP is optional and master-level config restart required; per-site H3 can change through approved revision. Enabled QUIC-specific throughput/soak and independent dependency/security review remain production acceptance (direct PHP benchmark measures disabled path, not QUIC throughput).
