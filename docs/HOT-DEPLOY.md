# Hot deployment and application lifecycle

PHrunner's Rust executable and embedded Zend engine are built separately from an application's PHP source. Deploying ordinary PHP source does not require recompiling Rust or rebuilding the server binary. This is a deployment benefit, not a unique claim: conventional PHP-FPM also supports source deployments, and compiled Go/Rust apps can use rolling releases or prebuilt binaries. Go is compiled, usually quickly; Rust build time varies by project and toolchain.

## Classic mode (default; verified)

- No application adapter required: standard PHP entrypoints and a fresh Zend request lifecycle for each HTTP request.
- Supplied php.ini enables OPcache timestamp validation and revalidation on each access. Atomically replace an existing source file with a new file with a changed modification timestamp. [release_gates.py](../tests/release_gates.py) verifies old-to-new PHP response from the same running server; [CI #47](https://github.com/StefanoV1989/Phrunner/actions/runs/47547083774) and [CI #50](https://github.com/StefanoV1989/Phrunner/actions/runs/47597272732) passed. The latter's database benchmark uses classic mode.
- Keep the binary running for compatible PHP source edits; existing native pools remain resident. For multiple-file deployments use a staged, coordinated release strategy: per-file rename is atomic, a series of renames is not. The current runtime pins validated application/public paths and file descriptors; do not assume swapping a symlink will retarget a running instance. Validate release layout, Composer dependencies, permissions and health before activation. Preserve old code for in-flight requests, use backward-compatible migrations (expand/contract), and test rollback. No universal zero-downtime multi-file release guarantee.
- Immutable OPcache settings, native extensions, ini, DB credentials/pool settings, startup entrypoint/worker/listener changes or binary updates require the appropriate restart/revalidation. No guarantee of hot swapping native code or arbitrary configuration.

## Optional persistent callback mode (explicit opt-in; worker generation reload verified)

Deploy the portable helper and adapt the same index.php with `phrunner_run_once` (worker-stable bootstrap) and `phrunner_on_request` (all request-dependent work including cleanup). In classic mode the helper runs both per request, so the adapter can be deployed and validated without changing the PHP runtime configuration. To actually activate persistent mode, configure `[php] persistent = true`, create a private regular `.phrunner-generation` file and restart/replace the instance. Adding PHP functions alone does not switch runtime modes: mode is selected at startup. See [callback contract](PERSISTENT-CALLBACK-EXPERIMENT.md).

Worker generation recycling on atomic marker replacement, invalid callback result or 10,000 callbacks is implemented. [inline_persistent.py](../tests/inline_persistent.py) and [persistent.py](../tests/persistent.py) verify fresh worker bootstrap after marker replacement and exception recycle. This is not a guarantee that new PHP class/function definitions, Composer files or process-wide OPcache entries are loaded safely for arbitrary code releases. A new Zend worker generation is not the same as replacing the whole process. Currently deploy persistent source/vendor/config changes through a process restart, or orchestrate a verified rolling/blue-green worker-instance replacement with separate loopback ports and health checks. The native edge can atomically reload host mappings; automatic supervision, full drain and generation-aware release switching are not yet a validated turnkey deploy system. No recompilation of PHrunner for PHP-only releases in either mode.

## CI/CD model

An application pipeline may run tests and Composer install in a build/staging environment, upload only application files/assets/dependencies, verify checksums and permissions, then activate a validated release. Classic single-file updates can be atomic without process restart. For coherent multi-file releases and persistent-mode changes, use staged release instances, health checks, compatible database migrations, atomic routing switch, in-flight drain and rollback; automate this externally until PHrunner owns and verifies that lifecycle. Do not copy over live vendor trees or depend on a simple symlink swap. Never place secrets or private deployment markers under public/.

## Target: native generation-aware hot deploy in both modes (not implemented)

Keep the same PHrunner binary and edge listener. Prepare a new release directory and independent PHP worker process generation (new OPcache state), validate it, route new requests atomically to the new generation, let prior requests drain with a deadline, retire old workers, preserve rollback. Make classic/persistent mode transitions explicit and optional, pin each request to exactly one release, and isolate response-cache namespaces by release. Test multi-file/vendor/class changes, failed startup, concurrent requests, rollback, database pool drain and bounded overlap. Do not claim this is implemented based on the current generation marker test alone.


## Experimental managed deployment checkpoint (2026-12-06)

Branch perf/hot-deploy, CI run 47630296333, initial implementation pending CI. Builds on the validated cgroup/recovery branch. Opt-in site deploy marker in a root-owned protected directory (mode 0600 marker, root-owned site-group 0640 revision TOML). Administrator publishes a new immutable configuration revision filename using atomic rename of the marker. Native Linux inotify watches its parent, with bounded 5s reconciliation for lost events; no per-request filesystem polling. Example master site addition:

```toml
[sites.limits]
cpu_millis = 2000
memory_mib = 1024
pids_max = 128

[sites.deploy]
marker = "/etc/saker/sites/example/deploy.marker"
generation_memory_mib = 512
generation_pids_max = 64
```

Marker contents: e.g. revision-002.toml (local filename in the same protected directory). Each revision points to its own application tree and PHP ini; immutable release publishing is an administrator contract, not enforced for every tenant source file. CPU shared across the aggregate site envelope; explicit per-generation memory/PID caps <= half parent reserve overlap capacity. Two generation leaves maximum, separate cleanup with cgroup.kill, one readiness-gated candidate, atomic replacement of the site channel shared by its aliases. Send SIGTERM to old worker, allow bounded 10s drain, then terminate and clear old generation descendants. Other sites' channel/PID/config untouched. Candidate with mismatched host or startup failure rejected; current in-memory revision kept. Rollback by republishing previous revision marker. Native readiness ACK is not a full application HTTP health probe. The test covers actual root cgroups, slow in-flight request, alternate release, invalid candidate, wrong host, rollback, unchanged second site and cleanup. No claim of successful tests until CI reports green.

Known limits: loopback only, root-owned deployment marker (tenant-facing authenticated API not implemented); no arbitrary recursive file watcher, no automatic PHP class-detection/restart on raw source changes, no durable last-good recovery when the master itself restarts with an invalid marker, no application-specific health check or automatic post-activation rollback, no independent parallel readiness monitor per site yet, no public deploy commands, no managed cron/service coexistence. A worker crash while another candidate is starting can delay that site's recovery, though HTTP routing to existing workers is independent. Cgroup limits must be dimensioned for concurrent generations and application needs. Keep old release immutable until drain completes. Future explicit deployment API must persist validated revision and desired state, independently validate ownership/paths and credentials, health-probe before publish, protect against OOM and resource contention, test concurrent updates, TLS and long-lived streams, and provide safe restart recovery. Continue keeping direct mode as internal benchmark control.
