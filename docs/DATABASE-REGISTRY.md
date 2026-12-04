# Multiple database connections and virtual host aliases
Status: approved architectural direction requested 2026-12-04; proposed configuration syntax, not implemented. Supersedes the single global native MySQL account/endpoint restriction as the target architecture. Keep current experimental native mode and CI working until migration is verified. Do not claim support for remote native MySQL, PostgreSQL, or virtual aliases yet.

## Goals
A PHP application may simultaneously open any supported combination of independent database connections (e.g. two MySQL databases, one PostgreSQL), using unchanged PDO APIs, framework connection config and normal credentials. Each connection can opt in to PHrunner pooling by choosing a configured virtual hostname; ordinary non-matching hostnames, IPs, Unix sockets and unrelated extensions retain stock PHP networking. No DNS or /etc/hosts changes, no global network namespace, no local TCP listener per alias for the physical MySQL path. Do not implement a MongoDB driver merely to allow MongoDB access.

## Proposed standalone configuration (illustrative)
Each alias is an admin-defined key under databases in the instance TOML.
```toml
[databases.database1]
driver = "mysql"
host = "127.0.0.1"
port = 3306
database = "gestionale"
username = "gestionale_user"
password_env = "DB1_PASSWORD"
pool_size = 24

[databases.database2]
driver = "mysql"
host = "192.168.1.20"
port = 3306
database = "anagrafica"
username = "anagrafica_user"
password_env = "DB2_PASSWORD"
pool_size = 8

[databases.database3]
driver = "pgsql"
host = "192.168.1.30"
port = 5432
database = "statistiche"
username = "statistiche_user"
password_env = "DB3_PASSWORD"
pool_size = 12
```
PHP: new PDO('mysql:host=database1;dbname=gestionale', $user, $password); and new PDO('pgsql:host=database3;dbname=statistiche', $user, $password). Normal PDO default ports or an explicitly matching virtual port; actual upstream port is independent. Initial contract: one alias = one driver/account/default schema or database/security policy and independent pool. For additional identities or databases create additional aliases even on same upstream; no automatic sharing across aliases. Preserve USE and supported session behavior under mandatory reset. Credentials match the configured authorized identity; never silently ignore PHP credentials or grant stronger upstream access. No default password literals in examples; prefer per-instance restricted secret files or secret injection, env references for development (PHP in that process may read its own environment). Never put cross-tenant secrets in worker environment or public roots. Redact DSNs/passwords/auth from logs.

## Alias resolution and direct access
Registry immutable per worker generation, indexed by canonical driver + exact normalized hostname + permitted virtual port; no suffix/glob interception and no SQL parsing. Validate duplicate/case collisions, alias syntax/length, driver and ports, resource bounds, conflicting credentials and unsupported options before activation. Short names database1/database2 allowed explicitly as requested; recommend reserved names such as database1.phrunner.invalid for deployments where real DNS collision or typo safety matters. Reserve that suffix in supported adapters: unknown reserved alias or wrong driver/port must fail closed, never DNS resolve or silently direct-connect. Exact registered name is reserved within that instance, including wrong driver/port; no reinterpretation as real DNS in supported adapters. Raw DNS/socket APIs and unrelated extensions are untouched; aliases are not general-purpose DNS names. Reject reserved alias recursion, real localhost/IP literals as new alias names; no interception of all TCP, no DNS hijacking. Real host matching legacy single-endpoint environment config remains a backward-compatibility mode only, cannot silently conflict with alias mode. Migrate explicitly or reject mixing until supported.
Normal PDO MySQL nonmatching connections delegate unchanged to original mysqlnd hooks; localhost retains its normal PHP Unix socket semantics, 127.0.0.1 is loopback TCP in the actual process/container namespace. PostgreSQL local defaults follow libpq. MongoDB/PHP extension, external HTTP and other drivers use their own normal network paths, subject to installed extensions, OS/network access and hosting egress restrictions. A configured alias that fails auth, pool acquisition, TLS, connection, protocol or reset must fail closed; no bypass to direct upstream, no automatic actor retry or SQL replay. Explicit direct connection to the genuine endpoint remains possible when OS/admin policy permits. In hosting, direct egress is a separately configurable administrator capability, not a pool security boundary; a malicious PHP program can use raw sockets unless OS/network policy forbids it.

## Registry, limits and lifecycle
Replace single NativeService/Settings assumption with instance-scoped registry of driver adapters and independently bounded pools, each with credentials and upstream connection strategy. Share Rust infrastructure (runtime/executor, admission/metrics/deadlines) where safe; do not share physical connection/session across pool identity, aliases, applications, tenants or worker generations. Pool maximum and configurable minimum/lazy warmup; no requirement to open every max connection on boot. Configurable per-instance/tenant aggregate connection budget, idle expiry, checkout timeout, queue limits, health/reconnect backoff. A request may hold multiple independent PDO leases simultaneously, including two handles to same alias; no per-request one-connection restriction and no query multiplexing. Bounded acquisition avoids indefinite cross-pool circular waits; document sizing for nested handles. Exhausted or unavailable pool fails only its own connection/request; optional readiness policy per alias; a failing optional DB must not prevent unrelated DB work. No global registry lock during network I/O. Physical default, actor explicit startup fallback for MySQL as currently verified; no fallback after a request started. Each PDO handle owns one lease until clean release; reset acknowledged before reuse, discard on any uncertain framing/I/O/commit. Never implement automatic distributed transactions or two-phase commit implicitly. Concurrent transactions on different DBs are independent and app owns cross-DB consistency.
Admin configuration reload via validated worker generation replacement and graceful draining, not live secret/endpoint mutation; credential rotation and revocation explicitly revoke/drain old generation according to policy. Metrics per alias (not credentials, SQL or request data): created/reused/reset/discarded, idle/active, timeout, failures, aggregate limits. No arbitrary user-supplied alias mapping through HTTP Host or PHrunnerFile.

## Hosting ownership
Global /etc/phrunner/phrunner.toml defines trusted edge listeners, TLS/routing and aggregate resource budgets; each /etc/phrunner/sites.d/<site-id>.toml contains application/UID/limits and its own [databases.*] entries (or references an admin-owned private per-site DB config). Site identity = configured stable site ID, not raw domain/Host. Multiple domains/aliases for the same application use same site worker generation/pools. Separate PHP processes and Linux identities for independent tenants; do not load every site's secrets into edge or any PHP worker. Edge passes trusted site ID by configured IPC routing, cannot select DB alias per inbound user header. Each worker receives only its own approved registry and secret references; global admin defaults may set caps but never share credentials/pools implicitly. Cross-tenant alias reuse (database1 in two sites) must resolve independently; one tenant cannot inspect or address another tenant's pool. Multiple processes for a site multiply pool maxima unless explicit global quota/shared safe service is designed; account for generations during reload. Tenant may manage own approved connections via restricted panel/API later, with admin validation, secret permissions and egress policy; PHrunnerFile remains routing only, not DB config.

## Implementation order and tests
1. After current SAPI/PHrunnerFile checkpoints, implement typed database registry and alias config validation, migrate MySQL native hook from singleton to exact alias lookup and pool selection. Preserve legacy env mode and single DB baseline. First native MySQL alias tests against two independent disposable MySQL endpoints/identities; remote transport must not be enabled beyond current loopback gate until TLS/auth/network security is reviewed and tested.
2. Test simultaneous independent PDO handles (including nested leases and same upstream/different schemas or credentials), overlapping transactions, isolation/reset, charset, prepared statements, endpoint routing, saturation/failure/uncertain commit in one pool while the other works; per-pool and aggregate metrics/limits, graceful drain. Test ordinary direct PDO by actual hostname/IP/Unix socket where available, wrong password/wrong alias driver/port/unknown reserved alias fail closed; real direct MongoDB compatibility is extension-dependent (test installed driver separately, no PHrunner Mongo adapter). Benchmark native alias overhead against exact endpoint baseline in same runner without response cache; preserve current MySQL CI gates.
3. Hosting/edge and reverse proxy as planned; per-site registry plumbing, separate UID/process, duplicate alias names in two sites with distinct DB data, no cross-tenant pool/credential access, reload/rotation and aggregate resource limits. No public deployment before security gates.
4. PostgreSQL native design: PDO_PGSQL uses libpq rather than mysqlnd, so do not assume MySQL VIO hooks apply. Investigate stable ABI-compatible interception of connection creation/host lookup and libpq session ownership (or deliberately designed private protocol transport) before choosing implementation. No universal alias promise for unsupported driver; do not inject global DNS or claim physical direct transport until validated. Implement separate PostgreSQL protocol/auth/TLS, prepared statements, transaction status, COPY/multi-result/unsupported-mode behavior, cancellation, mandatory acknowledged session reset/discard (e.g. ROLLBACK if needed then verified DISCARD ALL and baseline restoration; test actual libpq/PDO semantics), uncertainty/no replay, equivalent benchmarking and failure coverage. Mixed two-MySQL + PostgreSQL fixture in same PHP request; direct non-alias connections remain native. Per-driver fallback only explicitly configured and validated.
5. Production gates: reviewed FFI/thread safety, remote authentication/TLS identity verification, DNS/egress policy, credential rotation, capacity/timeout/fault/fuzz/long soak, site isolation and real framework fixtures. No support claim until CI passes.

## Database priority clarification
Implement and optimize MySQL multi-alias registry first. PostgreSQL deferred as independent adapter design with separate tests and matched benchmarks; choose native mechanism from evidence rather than copying mysqlnd. No claim of one database being faster without comparable workload and hardware. Docker support must distinguish actual Compose DNS hosts from PHrunner internal aliases; preserve direct access and review remote TLS/network policy. See DOCKER-ROADMAP.md.

## Standard server virtual-host default
No required hosting switch. Per-site independent DB registries in standard installed server config; same genuine DB endpoint/schema may be intentionally used by several sites but never implicit cross-site pool/credential sharing. No DB required for static/PHP without DB. See SERVER-INSTALLATION.md.
