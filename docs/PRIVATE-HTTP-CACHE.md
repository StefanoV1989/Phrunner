# Private authenticated response cache — proposed contract (not implemented)

Public response caching is opt-in by route and retains mandatory credential
vetoes. The independent private mode is intended for authenticated GET APIs.
Do not reinterpret an existing public Cache rule as permission to cache
authenticated responses.

Proposed SakerFile syntax:
```
Cache On
Cache Private Exact /api/products TTL=30
Cache Private Prefix /api/catalog TTL=60
NoCache Exact /api/catalog/availability
```

## Authentication is part of the cached result

A matching credential is not proof that it is still valid. The same Bearer
token can expire or be revoked; permission changes, logout, disabled accounts,
tenant membership and resource authorization also affect eligibility. Merely
parsing a JWT exp claim is not signature verification and is not sufficient.

Preferred design: explicit application authorization gate, executed for each
request (including hits), before returning a cached private payload. It must
validate authentication and resource authorization and derive an opaque
principal/tenant/security-context identity. A trusted integration can perform
this in native Rust or in PHP middleware; PHP middleware means PHP still runs
on hits, but expensive controller/database/serialization work can be skipped.
Generic PHP applications cannot have their custom authorization semantics
inferred by the runtime.

Optional faster full-response mode requires an explicit, trusted application
authorization lease, not inference from HTTP status or a JWT string alone.
The application must attest successful authentication AND route authorization
and a finite deadline, with effective expiry no later than the authenticated
credential/session deadline and configured route TTL. No valid lease means
no storage. The runtime cannot promise immediate revocation for an arbitrary
application that does not integrate invalidation. Disable this mode unless
revocation/permission changes are coordinated with cache invalidation.
A future native authorization provider can revalidate on each hit instead.

## Isolation and invalidation

- Use separate public/private namespaces and per-site/release cache instances.
- Only GET with a known empty body in the initial implementation. Do not cache
  POST/PUT/PATCH/DELETE or unsafe reads. No automatic replay of writes.
- Exact original and effective path/query, authority, scheme, protocol,
  relevant request-header context and verified security scope. For a strict
  credential-scoped mode, use a keyed cryptographic digest of the full incoming
  Authorization value and any other allowed credential/context headers; do not
  store raw tokens in cache keys, logs, metrics or eviction indexes. Reject
  ambiguous/duplicate credentials; do not silently merge values. Include
  tenant/session context and reject unknown personalization dimensions.
- Credential partitioning is not enough: apply current authorization checks
  or the explicit lease and revocation contract above before every hit.
- NoCache path/header vetoes always win. Never store token-issuing responses,
  Set-Cookie, streaming, errors, or no-store. Cache-Control: private is
  compatible only with the verified private namespace; never turn it public.
  HTTP responses must not become shared-cacheable downstream. Keep response
  header policy conservative and do not cache sensitive login/refresh routes.
- Effective TTL is min(route TTL, verified authorization/session lifetime,
  any stricter response freshness limit). Use monotonic expiry derived from a
  verified absolute deadline; do not extend on hits. Fail closed on uncertainty.
- Revocation, logout, account/permission changes and resource updates must
  invalidate relevant entries and fence in-flight fills after the committed
  change. Existing site clear/purge is conservative but cross-generation and
  multi-process invalidation need a coordinated mechanism. Already admitted
  responses cannot be recalled. No claim that deleting a token client-side
  invalidates a server-side cache.
- Do not enable by default. Expose explicit route/private controls in the
  future panel, bounded per-site storage, no raw credentials in diagnostics.

## Acceptance tests and benchmarks

Separate credentials/users/tenants, same credential repeat, expired token
replay, invalid signature, revoked token replay, changed permissions, changed
query and header, no-store, logout, in-flight revocation, concurrent hot
deployment, and public/private namespace isolation. Compare cache OFF,
authenticated gate + hit, full authorized controller, unique credentials and
revocation overhead on the same host. Full-response lease mode needs separate
tests and an explicit threat model before release. No change to the current
public cache until the authenticated contract is implemented and validated.
