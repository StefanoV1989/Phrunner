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
