#!/usr/bin/env bash
# Isolated disposable databases only. Same runner, runtime, seed and CPU budget.
# ABBA blocks reverse both engine order and stock/native timing order.
set -euo pipefail
root="$PWD"
out="$root/competitive-results/db-crosscheck"
mkdir -p "$out"
cpus="$(python3 -c 'import os; a=sorted(os.sched_getaffinity(0)); assert len(a)>=4; print(",".join(map(str,a[:4])))')"
export SAKER_BENCH_CPUS="$cpus"
printf 'shared_application_load_database_cpu_set=%s\napp_memory=2g\ndb_memory=2g\n' "$cpus" > "$out/topology.txt"
lscpu > "$out/host-cpu.txt"
mysql_query() { docker exec saker-fixture-mysql mysql -N -B -uroot -pphrunner-ci-root-only -e "$1"; }
pg_query() { docker exec -e PGPASSWORD=phrunner-ci-test-only saker-fixture-postgres psql -w -h 127.0.0.1 -p 15432 -U phrunner_ci -d phrunner_ci -Atc "$1"; }
docker update --cpuset-cpus "$cpus" --memory 2g --memory-swap 2g saker-fixture-mysql saker-fixture-postgres
for db in mysql postgres; do
    docker inspect --format '{{.Image}} {{json .HostConfig.CpusetCpus}} {{.HostConfig.Memory}}' "saker-fixture-$db" > "$out/$db-container.txt"
    docker stop -t 30 "saker-fixture-$db" >/dev/null
done
fail=0
for block in 0 1 2 3; do
    case "$block" in 0|3) db=mysql; other=postgres;; *) db=postgres; other=mysql;; esac
    docker stop -t 30 "saker-fixture-$other" >/dev/null 2>&1 || true
    test "$(docker inspect -f '{{.State.Running}}' "saker-fixture-$other")" = false
    docker start "saker-fixture-$db" >/dev/null
    base="$RUNNER_TEMP/db-crosscheck-$block-$db"
    dest="$out/block-$block-$db"
    mkdir -p "$base" "$dest"
    if [[ "$db" == mysql ]]; then
        for i in {1..90}; do if mysql_query 'SELECT 1' >/dev/null 2>&1; then break; fi; sleep 1; done
        test "$(mysql_query 'SELECT CONCAT(@@GLOBAL.innodb_flush_log_at_trx_commit,"/",@@GLOBAL.sync_binlog);')" = 1/1
        mysql_query 'SELECT VERSION(),@@GLOBAL.innodb_flush_log_at_trx_commit,@@GLOBAL.sync_binlog,@@GLOBAL.log_bin,@@GLOBAL.innodb_buffer_pool_size;' > "$dest/db-settings.tsv"
        python3 benchmarks/plain_mysql_suite.py "$base/app" "$base/suite.json" --mysql-sync-reset --compare-engines
        modes=(saker-callback-warm saker-callback-warm-poll-pool saker-callback-warm-poll-sync-pool)
    else
        for i in {1..90}; do if pg_query 'SELECT 1' >/dev/null 2>&1; then break; fi; sleep 1; done
        test "$(pg_query "SELECT current_setting('fsync')||'/'||current_setting('synchronous_commit')||'/'||current_setting('full_page_writes')")" = on/on/on
        pg_query "SELECT version(),current_setting('fsync'),current_setting('synchronous_commit'),current_setting('full_page_writes'),current_setting('shared_buffers')" > "$dest/db-settings.tsv"
        python3 benchmarks/plain_mysql_suite.py "$base/app" "$base/suite.json" --postgres --compare-engines
        modes=(saker-callback-warm saker-callback-warm-pool)
    fi
    common=(--app "$base/app" --suite "$base/suite.json" --binary-dir "$RUNNER_TEMP/saker-bin" --callback-jit-matrix --matrix-fail-fast --matrix-workers 16 --matrix-jits tracing --concurrency 64 --seconds 5 --repeats 2)
    run_native() {
        if ! python3 -u benchmarks/competitive_framework.py "${common[@]}" --output "$dest/native" --matrix-modes "${modes[@]}"; then
            printf 'FAILED\n' > "$dest/native-status.txt"; fail=1
        else printf 'VALIDATED\n' > "$dest/native-status.txt"; fi
    }
    run_stock() {
        if ! python3 -u benchmarks/competitive_framework.py "${common[@]}" --output "$dest/stock-pdo" --matrix-modes saker-callback-warm-pdo-persistent; then
            printf 'NOT VALIDATED\n' > "$dest/stock-status.txt"; fail=1
        else printf 'VALIDATED (clean-workload diagnostic only)\n' > "$dest/stock-status.txt"; fi
    }
    if (( block < 2 )); then run_native; run_stock; else run_stock; run_native; fi
    docker stop -t 30 "saker-fixture-$db" >/dev/null
done
python3 - "$out" <<'PY'
import json,pathlib,statistics,sys
root=pathlib.Path(sys.argv[1])
groups={}
for block in sorted(root.glob('block-*')):
    engine=block.name.rsplit('-',1)[-1]
    for arm in ('native','stock-pdo'):
        path=block/arm/'jit-samples.json'
        status=block/('native-status.txt' if arm=='native' else 'stock-status.txt')
        if not path.exists() or not status.read_text().startswith('VALIDATED'):continue
        for row in json.loads(path.read_text()):
            groups.setdefault((engine,row['runtime'],row['endpoint']),[]).append(row)
lines=['# Same-run database cross-check','','16 workers, C64, tracing, ABBA blocks, 4 samples per complete configuration. Stock PDO is a clean-workload diagnostic, not equivalent session isolation.','',
       '| Engine | Mode | Endpoint | Samples | Median RPS | Median p95 ms | Median p99 ms |',
       '|---|---|---|---:|---:|---:|---:|']
for (engine,mode,endpoint),rows in sorted(groups.items()):
    if len(rows)!=4:continue
    med=lambda k:statistics.median(r[k] for r in rows)
    lines.append(f'| {engine} | {mode} | {endpoint} | {len(rows)} | {med("rps"):.0f} | {med("p95_ms"):.3f} | {med("p99_ms"):.3f} |')
report='\n'.join(lines)+'\n'
(root/'crosscheck.md').write_text(report)
print(report,flush=True)
PY
test "$fail" -eq 0
