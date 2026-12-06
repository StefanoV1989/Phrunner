# Optional process supervisor — planned, not implemented

User-confirmed requirement 2026-12-04. Implement only after core MySQL measurement and DB compatibility/security milestones, not in the normal HTTP path. Manage arbitrary trusted long-running commands, not a hardcoded Workerman adapter.

## Proposed CLI
Examples (syntax to be implemented; arguments after -- are passed verbatim):
```sh
phrunner process start --name ariel-queue --cwd /srv/ariel -- php ariel queue run start
phrunner process start --name laravel-queue --cwd /srv/laravel -- php artisan queue:work
phrunner process start --name laravel-scheduler --cwd /srv/laravel -- php artisan schedule:work
phrunner process start --name websocket --cwd /srv/app -- php server.php start
phrunner process start --name socket --cwd /srv/app -- php socket.php
phrunner process list
phrunner process status ariel-queue
phrunner process logs ariel-queue
phrunner process restart ariel-queue
phrunner process stop ariel-queue
```
Ariel example reflects owner's command; verify actual argv in the PRIVATE repository before claiming compatibility. PHrunner should not append or strip arbitrary command flags automatically. Optional auto-name may be generated, but persistent identity must be stable.

## Lifecycle
- Foreground child required: Workerman uses its own start argument, without -d. Debug/foreground labeling does not by itself establish production error settings; configure logging/error reporting separately. A supervisor must not mistake a deliberately daemonized parent exit for a crash and spawn duplicate servers. Document unsupported self-daemonization and detect/stop restart storms. No automatic reverse proxy or forwarding to Workerman.
- Spawn with Rust process API, executable and argv separately, trusted admin only, explicit cwd and restricted environment. Use installed/bundled compatible PHP CLI (embedded HTTP SAPI is not CLI); include CLI distribution decision in packaging. Do not launch arbitrary commands through HTTP. Restrict Unix control socket permissions; authenticate local admin operations.
- Process group ownership, track real PID and descendants, stop gracefully then bounded kill, reap children, prevent orphan processes and duplicate names. Handle process exit/restart and service shutdown; preserve intentional stop across restart. Bounded exponential backoff, configurable restart policy, crash-loop circuit breaker, distinguish normal one-shot command from persistent service.
- Status: PID, uptime, exit code, restart count, CPU, RSS/process-tree semantics; capped rotating stdout/stderr logs, avoid credential logging, least privilege. Persist config securely, not secrets on command line.
- Validate with simple infinite PHP loop, PHP socket listener, Workerman HTTP/WebSocket foreground, Laravel queue:work and schedule:work, and owner-provided Ariel CLI privately. Test crash/restart, manual stop, child forks, daemonization misuse, signal propagation, duplicate ports, resource limits and log rotation. Default core must remain independent.

## PM2-style table (mandatory when implemented)
ID, unique name, PID (real foreground leader; optional descendant count), status (starting/online/stopping/stopped/backoff/failed/exited), uptime, automatic restart count, manual restart count, last exit code/signal, CPU %, RSS, working directory and command (redact secrets). List/status must distinguish intentional stop, crash/backoff and completed one-shot. Reset counters only via explicit admin action. Persist state safely across daemon restarts; never reuse a stale PID without verifying process identity. JSON output for automation and logs with rotation.


## Saker managed hosting requirements (owner-approved 2026-12-06)

The service manager and scheduler are first-class headless SakerPHP control-plane features, usable via CLI without SakerPanel. Do not confuse the already tested native HTTP satellite supervisor with arbitrary application process supervision: this latter feature and cron execution remain planned. Preserve the foreground PHP CLI model, no execution in HTTP Zend request threads or master, no mandatory PM2/Workerman dependency. Resolve literal `php` in a site's command to its pinned, packaged compatible PHP CLI and explicit CLI configuration (document differences in SAPI-specific directives/extensions); never silently use system PHP or share HTTP worker PDO pools. Example future commands (illustrative only):
```sh
saker php --site SITE -- ariel sync:run
saker process start --site SITE --name sync -- php ariel sync:run
saker process list --site SITE
saker process restart sync --site SITE
saker process logs sync --site SITE
saker process stop sync --site SITE
saker cron add --site SITE --name sync-daily --schedule '0 2 * * *' -- php ariel sync:run
```
Ariel's actual command behavior and whether it daemonizes must be verified privately before integration; no private source or credentials in public tests. Commands run outside the HTTP worker in separate processes, within the same site's Linux identity/security boundary, with its matching runtime, approved environment/secrets, cwd and cgroup budget. Exact argv, no shell interpolation, no privileged shell, no cross-site execution. A tenant authorized for app command execution already has code execution as that tenant; never elevate it. Restrict service binding and ports, ingress/egress and resource consumption; no automatic exposure of Workerman ports. Support approved non-PHP executables (e.g. Node) only when installed/admin allowed and confined; PM2 replacement is a goal for supervised services, not full PM2 feature parity. Persistent service registry with stable site-scoped names, desired state, restart policies, capped backoff, crash-loop breaker, cgroup/process-tree stop/reap including descendants, resource budgets and logs. Separate supervisor/control process from public ingress where appropriate. Service shutdown/restart must not accidentally restart an intentionally stopped service; PHP version changes require explicit compatible generation rollout, not silent system PHP fallback. systemd (or container init) supervises Saker itself.

### Cron scheduler (new required feature, not implemented)

Site-scoped registry, standard five-field cron syntax (validate, document day-of-week/day-of-month semantics), explicit IANA timezone, DST behavior and clock-change policy, durable last-run and bounded history. UTC default, skip missed runs by default (explicit bounded catch-up optional), default no overlapping executions of the same job, optional bounded overlap only with permission. One-shot execution separate from persistent services; per-job timeout, process-tree cancellation, exit status, stdout/stderr caps, retry policy off by default, alert hooks, concurrency/site/global limits. Persist claims/run identities transactionally to avoid duplicate dispatch; do not promise exactly-once side effects after crash (jobs should be idempotent). Never run as root or in the HTTP satellite. Use same versioned CLI/OS identity/sandbox/cgroups/approved env and command validation as services. Tenant cannot see another site's names, logs, arguments, secrets, or histories. Explicit admin grants for creating/editing/running/suspending jobs; cross-tenant tests including crafted IDs, concurrent edits, log pagination, DST, missed ticks, restart, timeout, child forks and crash recovery. No scheduler execution in HTTP request path.

See [SAKERPANEL-TENANCY.md](SAKERPANEL-TENANCY.md) for authorization model. These are requirements, not implemented CLI commands.
