# SakerPHP — current implementation manual

Source snapshot: [4b7c450](https://github.com/StefanoV1989/Phrunner/commit/4b7c450839fe2459660b49bdac9f48bb438ce21a). Development candidate, not a production release. Public ingress, isolated hosting and native ACME are implemented candidates; the final security and compatibility gates remain open. Configurable ARI policy passed offline regression CI 48242059889; the durable retry/status addition is under CI. Neither is yet verified end-to-end with a real CA. This manual describes the source as of the snapshot, not promises for later releases. Historical design notes may use older names or describe features before implementation.

| Reference | Contents |
|---|---|
| [Quick start and architecture](quick-start.md) | Standalone, static and PHP applications, isolated hosting, deployment and rollback |
| [SakerFile language](sakerfile.md) | Complete current grammar, flags, conditions, cache, examples, errors |
| [TOML configuration](configuration.md) | Worker/master, runtime catalog, deploy, resource limits, TLS and ACME |
| [CLI reference](cli.md) | Public commands, arguments, permissions and usage |
| [PHP and databases](php-databases.md) | Native PHP, INI and extensions, persistent mode, MySQL/PostgreSQL |
| [Certificates and ACME](tls.md) | Manual TLS, first issuance, renewal and policy, planned failover |
| [Documentation requirements](../DOCUMENTATION-ROADMAP.md) | Documentation gate for every development milestone |

Status sources: [STATUS.md](../STATUS.md) and [ROADMAP.md](../../ROADMAP.md). Detailed historical design and individual CI checkpoints remain in the surrounding docs directory. The complete build script already includes docs in the main archive. The new examples are source-reviewed, not independently executed in this documentation-only commit.

Conventions: `sakerphp` is the public command; `phrunner` and `phrunner-master` are internal executables. `SakerFile` is case-sensitive, without extension. Examples use illustrative paths, users, domains and placeholders; provision actual files, permissions and DNS before running them. Do not copy placeholders as secrets or assume global installation. Never expose experimental builds as production-ready.

Latest incremental reference: durable retry and offline TLS status candidate (see tls.md and cli.md). The original snapshot above remains the source of the initial manual; subsequent features extend it in their implementation commits.

Incremental reference: issued-material recovery candidate (TLS manual), retry/status regression passed CI 48263976735; recovery CI pending.

Incremental reference: issued recovery verified in CI 48273211796; native CA Retry-After candidate documented in tls.md (CI pending).

Incremental reference: native CA Retry-After CI 48306908934 green (real CA verification remains open); manual-primary failover selector candidate documented in tls.md/configuration.md/cli.md, CI pending.

Incremental reference: failover selector CI 48414968309 green; native standby preparation phase 2 candidate in tls.md (CI pending).

Incremental reference: native standby preparation CI 48427251107 green; independent standby renewal phase 3 candidate documented in tls.md, CI pending.

Incremental reference: standby renewal CI 48449823313 green; scheduled failover phase 4 candidate in TLS/CLI, CI pending. Full performance benchmark now required at macroarea closure, not every feature.

Incremental reference: scheduled failover CI 48453420895 green; optional TLS leaf-expiry enforcement candidate in TLS/configuration pages (CI pending).

Incremental reference: expiry integration passed (full prior regression still running at branch start); TLS notification candidate in TLS/configuration/CLI pages, CI pending.

Incremental reference: expiry and notification regressions green; controlled Pebble integration candidate in TLS page, CI pending; no new public config/commands.

Incremental reference: real Pebble lifecycle CI green; live supervisor acceptance plus closing performance gate candidate, see TLS. No new public keys or commands.

Verified HTTPS macroarea: f8319e8, full CI 48482360097 and CLI 48482360056 green; see TLS for exact performance gate and operational checks still open.

[Static HTTP guide](static-http.md) — candidate validators, cache headers, MIME and ranges; batch CI pending.

Static HTTP batch B adds large-file streaming, gzip/Brotli and precompressed variants; see static guide. A/B not yet verified.

- [HTTP access policy](access.md) — IP allow/deny, trusted identity and request rate (candidate).
