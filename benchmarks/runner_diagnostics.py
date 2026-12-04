#!/usr/bin/env python3
"""Short fixed-work runner probes; no secrets, external network or runtime tuning."""
import hashlib
import json
import os
import pathlib
import platform
import statistics
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'benchmark-results' / 'runner'
OUT.mkdir(parents=True, exist_ok=True)
stage = sys.argv[1]
if stage not in ('before', 'after'):
    raise SystemExit('expected before or after')

def read(path):
    try:
        return pathlib.Path(path).read_text().strip()
    except OSError:
        return None

def command(args):
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None

def snapshot():
    return {p: read(p) for p in (
        '/proc/stat', '/proc/loadavg', '/proc/pressure/cpu', '/proc/pressure/io',
        '/proc/pressure/memory', '/sys/fs/cgroup/cpu.max', '/sys/fs/cgroup/cpu.stat',
        '/sys/fs/cgroup/cpuset.cpus.effective', '/sys/fs/cgroup/memory.max')}

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

# Identical fixed data/work count, report both CPU and wall time, three samples.
data = b'\x5a' * (1024 * 1024)
samples = []
before = snapshot()
for _ in range(3):
    t = time.perf_counter()
    cpu = time.process_time()
    for _ in range(256):
        hashlib.sha256(data).digest()
    samples.append({'wall_s': time.perf_counter() - t, 'cpu_s': time.process_time() - cpu})
after = snapshot()
source = {}
for name in ('src', 'native', 'scripts', 'build.rs', 'Cargo.toml', 'Cargo.lock', 'php.ini'):
    path = ROOT / name
    for file in sorted(path.rglob('*') if path.is_dir() else [path]):
        if file.is_file():
            source[str(file.relative_to(ROOT))] = digest(file)
report = {
    'stage': stage, 'image_os': os.environ.get('ImageOS'), 'image_version': os.environ.get('ImageVersion'),
    'kernel': platform.release(), 'logical_cpus': os.cpu_count(),
    'affinity': sorted(os.sched_getaffinity(0)), 'lscpu': command(['lscpu']),
    'memory': command(['free', '-h']), 'rust': command(['rustc', '-Vv']),
    'php': command([str(ROOT / '.build/php/bin/php'), '-v']),
    'mysql_image': command(['docker', 'inspect', '--format', '{{.Image}}', 'phrunner-ci-mysql']),
    'mysql_version': command(['docker', 'exec', 'phrunner-ci-mysql', 'mysqld', '--version']),
    'runtime_source_sha256': source,
    'binary_sha256': digest(ROOT / 'target/release/phrunner'),
    'before': before, 'after': after, 'sha256_256mib_samples': samples,
    'sha256_median_wall_s': statistics.median(s['wall_s'] for s in samples),
    'sha256_median_cpu_s': statistics.median(s['cpu_s'] for s in samples),
}
(OUT / f'{stage}.json').write_text(json.dumps(report, indent=2))
print('RUNNER_DIAGNOSTICS', stage, flush=True)
print(report['lscpu'], flush=True)
print('RUNNER_PROBE', json.dumps({k: report[k] for k in ('logical_cpus','affinity','kernel','image_version','mysql_image','mysql_version','binary_sha256','sha256_median_wall_s','sha256_median_cpu_s')}), flush=True)
print('RUNNER_CPU_LIMITS', json.dumps({k:v for k,v in after.items() if k.startswith('/sys/fs/cgroup') or k.startswith('/proc/pressure')}), flush=True)
