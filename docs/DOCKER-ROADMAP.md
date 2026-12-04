# Distribution roadmap: native Linux first, Docker also supported
Status: planned, requested 2026-12-04. No public image or Docker Hub account/repository has been created. Names, tags and configuration below are proposals, not working commands for the current release. Native Linux install remains the primary deployment model; Docker is optional, not a runtime dependency.

## Native Linux
One binary with embedded PHP ZTS, matching runtime libraries and explicit optional extensions, no required Nginx, Apache, PHP-FPM, or Docker. Release versioned Linux packages/checksums, documented distro/ABI support, non-root systemd services, independent per-instance/site configuration, upgrade/rollback, graceful shutdown and host security. Use existing x86_64 build first; add tested aarch64/arm64 builds rather than assuming compatibility. Native and container artifacts for a given version must derive from the same source revision and PHP/extension ABI, without runtime feature forks.

## Docker images
Maintain the Dockerfile(s) and release workflows in the PHrunner GitHub repository. Start with a reproducible multi-stage glibc-based build/runtime image, compatible system libraries, ca-certificates, PHP configuration and binary. No second embedded PHP installation or FPM requirement for the web request path. Optional matching PHP CLI/Composer tooling in a separate dev variant or documented companion build image; ensure php.ini/extensions and PHP version match runtime. Build/publish linux/amd64 first; native-tested linux/arm64 next (important for Apple Silicon and ARM servers); multi-platform OCI manifest only after both platforms pass smoke/compatibility. Do not claim Alpine/musl compatibility before validation.
- Non-root foreground process, exec-form ENTRYPOINT, SIGTERM/SIGINT graceful shutdown and container stop timeout, bounded worker/pool/admission and memory resources, read-only application mount when appropriate, private writable session/upload/cache/log paths, read-only config, no secrets baked into layers, minimal Linux capabilities and no privileged or Docker socket mount. Document UID/GID and volume permissions.
- Separate explicitly configured container listener (0.0.0.0:8080 inside isolated container), not a silent weakening of native default loopback gate. Publish local development port to host loopback (127.0.0.1:8080:8080). Current binary rejects non-loopback listeners; this must be implemented and tested safely before a usable Compose image. Public-facing production traffic requires the same TLS/host/proxy/security gates as native installs.
- Real DB host names in container network resolve normally via Docker DNS. PHrunner aliases remain internal to supported database adapters; e.g. virtual database1 maps to actual Compose service mysql on port 3306. Do not require host networking or Docker DNS changes. Current native MySQL only allows loopback; reviewed remote endpoint/TLS/auth policy and appropriate container networking must precede native pooling against a separate Compose DB. Direct PDO to the real service remains stock PHP behavior. Never assume localhost refers to another container or the host machine.
- Bind mount project root for local development and keep automatic source/PHrunnerFile reload; framework public root configurable. Production image may COPY application/vendor during deploy instead; build dependencies and Composer install explicit. Per-site credentials via injected secrets, not image layers; optional development env references. Separate containers/processes for unrelated tenants; isolation and egress limits remain necessary.

## Proposed development example (not runnable until image and config are implemented)
Image name candidate phrunner/phrunner (namespace availability not checked). Use an actual released immutable version in deployment, never assume this placeholder tag exists.
```yaml
services:
  app:
    image: phrunner/phrunner:VERSION
    command: ["--config", "/etc/phrunner/phrunner.toml"]
    ports:
      - "127.0.0.1:8080:8080"
    volumes:
      - ./:/app
      - ./phrunner.toml:/etc/phrunner/phrunner.toml:ro
    environment:
      DB_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
  mysql:
    image: mysql:8.4
    environment:
      MYSQL_DATABASE: app
      MYSQL_USER: app
      MYSQL_PASSWORD: ${DB_PASSWORD:?set DB_PASSWORD}
      MYSQL_ROOT_PASSWORD: ${MYSQL_ROOT_PASSWORD:?set MYSQL_ROOT_PASSWORD}
    volumes:
      - mysql-data:/var/lib/mysql
volumes:
  mysql-data:
```
The TOML would set application root /app, public subdirectory public, listener 0.0.0.0:8080 (explicit container mode), native alias database1 upstream host mysql, port 3306, account app, database app, password_env DB_PASSWORD. PDO uses database1; ordinary stock driver uses mysql for direct access. ini path must exist outside application root. Add database readiness/health check and startup/reconnect policy before publishing a runnable example. This is intended for local Ariel, Laravel and other Composer projects without Nginx/FPM/artisan serve; framework compatibility is a separate CI gate. No proprietary Ariel source in public examples. Supply a generic PHP fixture, Laravel example, and private Ariel migration example only in private repository.

## Registry and publishing
Prefer project-owned Docker Hub organization/namespace (candidate phrunner; availability and terms not verified), repository phrunner, public maintained image. Initially self-publish with release-tag GitHub Actions using narrowly scoped Docker Hub credentials stored as repository/environment secrets, protected release environment and explicit approval for first publication. No publishing from untrusted PRs, no credentials in source/logs. Optional GHCR mirror; source of truth remains GitHub release and signed digests. Suggested tags: exact version, minor/major only after stable policy, stable/latest only stable verified releases, explicit experimental/dev tags for pre-release. Retain immutable digest references, labels for source/revision/version/license, SBOM, provenance, vulnerability scanning, signing, rollback and security updates/rebuilds. No tag named latest implying production readiness before stable gate.
Docker Official Images program is a distinct reviewed distribution path: Docker builds and publishes official library images, project maintainers maintain Dockerfiles/upstream integration. See https://docs.docker.com/docker-hub/repos/manage/trusted-content/official-images/ and https://github.com/docker-library/official-images; NGINX example https://github.com/nginx/docker-nginx. Consider Docker-Sponsored Open Source separately if eligible (https://docs.docker.com/docker-hub/repos/manage/trusted-content/dsos-program/); no promise of acceptance or official namespace. Start with own namespace; do not create an account or publish until explicitly authorized.
## CI and release gates
Build local OCI image in CI, verify no root, no hidden secrets, binary/version/ABI, actual HTTP request, PHP form/upload/session, source hot edit, native MySQL alias and direct PDO over Compose network, container stop/drain and restart, health/readiness, mount permissions, cap resource usage, reproducible versioned build and scan. Same runner matched native vs container comparison with identical PHP, DB, CPU/memory/network topology and concurrency; disclose Docker networking differences. Test published digest and architecture-specific manifests. Production image must pass all native production security gates; Docker is not a shortcut around them. Build and test container support after multi-DB MySQL registry and required networking/hosting security, keep PostgreSQL separately scheduled; optional development preview explicitly experimental and local-only. Public stable release only after all agreed production gates.

## Unified configuration contract
Docker uses the same standard virtual-host config as installed Linux, even for one project; the previous single-instance Compose example is illustrative and must be migrated to the finalized one-site vhost schema. No separate public standalone mode, no required applications/ directory. Mount project root/config as appropriate; test Host routing, local port publishing, trusted proxy policy and graceful shutdown. See SERVER-INSTALLATION.md.

## Framework-neutral examples (latest scope)
Do not develop a private Ariel integration or migration example. Docker and native examples target standard PHP, Laravel, Symfony, CakePHP, WordPress as validated; same config model and no framework code changes. PHanel parked.
