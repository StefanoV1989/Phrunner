#!/usr/bin/env python3
"""Same-run exploratory native MySQL thread/pool/transport sweep (disposable DB only)."""
import json
import os
import pathlib
import re
import statistics
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'benchmark-results/mysql/native-sweep'
# C50 to exercise up to 32 active PHP threads. Repeated 12/12 drift control.
CONFIGS = [(12, 12), (16, 16), (20, 20), (24, 24), (32, 32), (12, 24), (24, 12), (12, 12)]
ROUNDS = 2
CASES = ('user', 'search', 'crud')
OUT.mkdir(parents=True, exist_ok=True)
env = dict(os.environ, PHRUNNER_NATIVE_MYSQL='1', PHRUNNER_NATIVE_BATCH_RESET='1')
for name in ('PHRUNNER_PROXY_PROFILE', 'PHRUNNER_SAPI_PROFILE', 'PHRUNNER_NATIVE_LEGACY_HANDSHAKE'):
    env.pop(name, None)
results = []
rows = ['# Native MySQL sizing sweep (C50, two rounds, unprofiled)',
        '', 'Same fixture and runner; alternating pair order. Exploratory, not a causal or external-runtime speedup claim.',
        'CPU/RSS cover PHrunner only, not MySQL or wrk. No cache; acknowledged reset remains mandatory.', '',
        '| Pass | PHP threads | DB slots | Transport | Case | RPS | p95 ms | p99 ms | CPU cores | RSS MiB |',
        '|---:|---:|---:|---|---|---:|---:|---:|---:|---:|']
for index, (threads, slots) in enumerate(CONFIGS):
    for physical in ((0, 1) if index % 2 == 0 else (1, 0)):
        transport = 'physical' if physical else 'actor'
        label = f'pass{index+1}-t{threads}-p{slots}-{transport}'
        dest = OUT / label
        run_env = dict(env, PHRUNNER_PROXY_MAX=str(slots), PHRUNNER_NATIVE_PHYSICAL=str(physical))
        subprocess.run([sys.executable, str(ROOT / 'benchmarks/mysql.py'), '--mode', 'native',
                        '--threads', str(threads), '--concurrency', '50', '--rounds', str(ROUNDS),
                        '--output', str(dest)], cwd=ROOT, env=run_env, check=True)
        log = (dest / 'server.log').read_text(errors='replace')
        match = re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true', log)
        if not match:
            raise RuntimeError(f'{label}: missing pool drain/accounting')
        created, reused, reset, discarded = map(int, match.groups())
        if not (0 < created <= slots and reused > 0 and reset == created + reused and discarded == 0):
            raise RuntimeError(f'{label}: inconsistent pool bounds/reset accounting')
        result = dict(pass_number=index+1, threads=threads, slots=slots, transport=transport, created=created,
                      reused=reused, reset=reset, discarded=discarded, cases={})
        for case in CASES:
            samples = json.loads((dest / f'{case}-samples.json').read_text())
            if len(samples) != ROUNDS or {s['round'] for s in samples} != set(range(1, ROUNDS + 1)) or any(s['c'] != 50 for s in samples):
                raise RuntimeError(f'{label}/{case}: unexpected sample set')
            med = lambda key: statistics.median(s[key] for s in samples)
            values = dict(rps=med('rps'), p95_ms=med('p95_us') / 1000,
                          p99_ms=med('p99_us') / 1000, cpu_cores=med('cpu_cores'),
                          rss_mib=med('rss_mib_end'))
            result['cases'][case] = values
            rows.append(f"| {index+1} | {threads} | {slots} | {transport} | {case} | {values['rps']:.2f} | "
                        f"{values['p95_ms']:.3f} | {values['p99_ms']:.3f} | "
                        f"{values['cpu_cores']:.2f} | {values['rss_mib']:.1f} |")
        results.append(result)
        # Preserve partial results on failed later configurations, without labeling them complete.
        (OUT / 'results.json').write_text(json.dumps(dict(complete=False, results=results), indent=2))
        (OUT / 'report.md').write_text('\n'.join(rows) + '\n\nINCOMPLETE until all pairs pass.\n')
(OUT / 'results.json').write_text(json.dumps(dict(complete=True, results=results), indent=2))
(OUT / 'report.md').write_text('\n'.join(rows) + '\n')
print('\n'.join(rows), flush=True)
