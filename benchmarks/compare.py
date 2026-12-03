#!/usr/bin/env python3
"""Serial same-runner benchmark of PHrunner, Nginx/FPM and Workerman.

No proprietary code, no response caching. Workerman retains the generated route
catalog; isolated runtimes rebuild it. Linux only, run from repository root.
"""
import contextlib, json, os, pathlib, signal, statistics, subprocess, sys, time, urllib.request

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'benchmark-results'/'comparison'
OUT.mkdir(parents=True,exist_ok=True)
PHP=ROOT/'.build/php-nts/bin/php'
FPM=ROOT/'.build/php-nts/sbin/php-fpm'
INI=ROOT/'php.ini'
APP=ROOT/'applications/benchmark'
ENV=dict(os.environ, PHP_INI_SCAN_DIR='')
CASES=[('ping','/ping','1,10,25,50,100'),
       ('route172','/route/172/999999','25'),
       ('route5000','/route/5000/999999','25'),
       ('middleware','/middleware','25')]

def write(path, content):
    path.write_text(content)
    return path

fpm_conf=write(OUT/'fpm.conf',f"""[global]
daemonize = no
error_log = {OUT}/fpm-error.log
[bench]
listen = 127.0.0.1:19000
listen.backlog = 512
pm = static
pm.max_children = 4
clear_env = yes
catch_workers_output = yes
chdir = {APP}
""")
nginx_conf=write(OUT/'nginx.conf',f"""daemon off;
worker_processes 1;
pid {OUT}/nginx.pid;
error_log {OUT}/nginx-error.log warn;
events {{ worker_connections 1024; }}
http {{
    access_log off;
    keepalive_timeout 65;
    server {{
        listen 127.0.0.1:18081;
        server_name localhost;
        root {APP}/public;
        location / {{
            include /etc/nginx/fastcgi_params;
            fastcgi_param SCRIPT_FILENAME {APP}/public/index.php;
            fastcgi_param SCRIPT_NAME /index.php;
            fastcgi_pass 127.0.0.1:19000;
        }}
    }}
}}
""")

def start(stack, cmd, name):
    log=stack.enter_context((OUT/f'{name}.log').open('wb'))
    proc=subprocess.Popen([str(x) for x in cmd],cwd=ROOT,env=ENV,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    def stop():
        try: os.killpg(proc.pid,signal.SIGTERM)
        except ProcessLookupError: pass
        try: proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            proc.wait()
    stack.callback(stop)
    return proc

def ready(port, processes):
    base=f'http://127.0.0.1:{port}'
    for _ in range(100):
        for p in processes:
            if p.poll() is not None: raise RuntimeError(f'Server process {p.pid} exited {p.returncode}; inspect logs')
        try:
            with urllib.request.urlopen(base+'/ping',timeout=2) as r:
                if r.status==200 and r.read()==b'{"ok":true}': break
        except OSError: pass
        time.sleep(.2)
    else: raise RuntimeError(f'Server on port {port} not ready')
    with urllib.request.urlopen(base+'/version',timeout=5) as r: info=json.load(r)
    assert info['php']=='8.5.13' and info['opcache'] and info['jit'] in ('disable','off','0',''), info
    return base,info

def benchmark(runtime, port, processes):
    base,info=ready(port,processes)
    assert info['zts'] == (runtime=='phrunner'), info
    (OUT/f'{runtime}-version.json').write_text(json.dumps(info,indent=2))
    print(runtime,info,flush=True)
    for case,path,concurrency in CASES:
        cmd=[sys.executable,str(ROOT/'benchmarks/run.py'),'--url',base+path,'--label',runtime+'-'+case,'--output',str(OUT),'--concurrency',concurrency]
        for proc in processes: cmd+=['--pid',str(proc.pid)]
        subprocess.run(cmd,check=True,env=ENV,cwd=ROOT)

with contextlib.ExitStack() as stack:
    p=start(stack,[ROOT/'target/release/phrunner','applications/benchmark','18080','4','128'],'phrunner')
    benchmark('phrunner',18080,[p])
with contextlib.ExitStack() as stack:
    p=start(stack,[FPM,'-c',INI,'-y',fpm_conf,'-F'],'fpm')
    # Wait for FastCGI listener before starting nginx.
    import socket
    for _ in range(100):
        if p.poll() is not None: raise RuntimeError('PHP-FPM exited; inspect fpm.log')
        try:
            with socket.create_connection(('127.0.0.1',19000),timeout=1): break
        except OSError: time.sleep(.2)
    else: raise RuntimeError('PHP-FPM not ready')
    n=start(stack,['nginx','-c',nginx_conf,'-p',OUT],'nginx')
    benchmark('fpm',18081,[p,n])
with contextlib.ExitStack() as stack:
    w=start(stack,[PHP,'-c',INI,ROOT/'benchmarks/workerman/server.php','start'],'workerman')
    benchmark('workerman',18082,[w])

rows=['# Same-runner comparison','',
      'PHP 8.5.13; four PHP execution slots each; OPcache on, JIT off; no response cache.',
      'NTS for FPM/Workerman; ZTS for PHrunner. Nginx has one HTTP worker.',
      'Route tests deliberately construct identical PHP catalogs per isolated request versus once per persistent Workerman worker.',
      'Aggregate RSS is an end-of-sample snapshot and counts shared pages multiple times; CPU is process-tree CPU-seconds / wall seconds (1 = one core).',
      '', '| Case | C | PHrunner RPS | FPM RPS | Workerman RPS | PHrunner / FPM | PHrunner / Workerman |','|---|---:|---:|---:|---:|---:|---:|']
details=['','## Latency and resources','','| Runtime | Case | C | p50 ms | p95 ms | p99 ms | CPU cores | RSS MiB |','|---|---|---:|---:|---:|---:|---:|---:|']
for case,_,concurrency in CASES:
    for c in map(int,concurrency.split(',')):
        rates={}
        for runtime in ('phrunner','fpm','workerman'):
            samples=json.loads((OUT/f'{runtime}-{case}-samples.json').read_text())
            subset=[s for s in samples if s['c']==c]
            assert len(subset)==4
            median=lambda k: statistics.median(s[k] for s in subset)
            rates[runtime]=median('rps')
            details.append(f"| {runtime} | {case} | {c} | {median('p50_us')/1000:.3f} | {median('p95_us')/1000:.3f} | {median('p99_us')/1000:.3f} | {median('cpu_cores'):.2f} | {median('rss_mib_end'):.1f} |")
        p,f,w=(rates[k] for k in ('phrunner','fpm','workerman'))
        rows.append(f'| {case} | {c} | {p:.2f} | {f:.2f} | {w:.2f} | {p/f:.2f}x | {p/w:.2f}x |')
report='\n'.join(rows+details)+'\n'
(OUT/'comparison.md').write_text(report)
print(report,flush=True)
