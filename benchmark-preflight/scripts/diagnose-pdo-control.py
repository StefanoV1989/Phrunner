#!/usr/bin/env python3
"""Reproduce the historical synthetic PDO workload and isolate new harness differences."""
import json,os,pathlib,re,shutil,subprocess as sp,time,urllib.request
ROOT=pathlib.Path.cwd();OUT=ROOT/'results'
OUT.mkdir(exist_ok=True)
def run(a,**kw):return sp.run(a,check=True,text=True,**kw)
def out(a):return sp.check_output(a,text=True)
def mysql(sql):
    return run(['docker','exec','-i','bench-db','mysql','-ubench','-pbench-ci-only','bench'],input=sql)
src=ROOT.parent/'applications/mysql-benchmark'
app=ROOT/'pdo-control-app'
if app.exists():shutil.rmtree(app)
shutil.copytree(src,app)
(app/'public/index.php').rename(app/'public/original.php')
(app/'public/index.php').write_text("""<?php
$path=parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH);
if ($path==='/__pdo' || $path==='/__pdo_noinit') {
    header('Content-Type: application/json');
    $options=[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_EMULATE_PREPARES=>false,PDO::ATTR_PERSISTENT=>false];
    if ($path==='/__pdo') $options[Pdo\\\\Mysql::ATTR_INIT_COMMAND]='SET NAMES utf8mb4 COLLATE utf8mb4_general_ci';
    $pdo=new PDO(getenv('PHRUNNER_BENCH_DSN'),getenv('PHRUNNER_BENCH_USER'),getenv('PHRUNNER_BENCH_PASSWORD'),$options);
    $q=$pdo->prepare('SELECT id FROM users WHERE id=?');$q->execute([1]);
    if ((int)$q->fetchColumn()!==1) {http_response_code(500);return;}
    echo '{"ok":true}';return;
}
require __DIR__.'/original.php';
""".replace('Pdo\\\\Mysql','Pdo\\Mysql'))
# Match historical seed exactly, and add the new probe's table.
seed=["CREATE TABLE phrunner_bench_authors (id INT PRIMARY KEY,name VARCHAR(80) NOT NULL) ENGINE=InnoDB;",
"CREATE TABLE phrunner_bench_posts (id INT PRIMARY KEY,author_id INT NOT NULL,title VARCHAR(100) NOT NULL,body VARCHAR(200) NOT NULL,INDEX(author_id),FOREIGN KEY(author_id) REFERENCES phrunner_bench_authors(id)) ENGINE=InnoDB;",
"CREATE TABLE phrunner_bench_writes (id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,value VARCHAR(80) NOT NULL) ENGINE=InnoDB;",
"INSERT INTO phrunner_bench_authors VALUES "+','.join(f"({i},'Author {i}')" for i in range(1,101))+";",
"INSERT INTO phrunner_bench_posts VALUES "+','.join(f"({i},{(i-1)%100+1},'Post {i}','Body {i}')" for i in range(1,10001))+";"]
run(['docker','run','-d','--name','bench-db','--network','host','-e','MYSQL_ROOT_PASSWORD=bench-root-only','-e','MYSQL_DATABASE=bench','-e','MYSQL_USER=bench','-e','MYSQL_PASSWORD=bench-ci-only','mysql:8.4.13','--bind-address=127.0.0.1','--port=13306','--mysqlx=OFF','--max-connections=128','--character-set-server=utf8mb4','--collation-server=utf8mb4_general_ci'])
for _ in range(90):
    p=sp.run(['docker','exec','bench-db','mysql','-h127.0.0.1','-P13306','-ubench','-pbench-ci-only','bench','-N','-e','SELECT 1'],capture_output=True,text=True)
    if p.returncode==0 and p.stdout.strip()=='1':break
    time.sleep(1)
else:raise RuntimeError('db readiness')
mysql('\n'.join(seed))
mysql((ROOT/'fixtures/seed.sql').read_text())
expected={'user':'{"id":42,"name":"Author 42"}','__pdo':'{"ok":true}','__pdo_noinit':'{"ok":true}'}
def validate(s):
    with urllib.request.urlopen('http://127.0.0.1:18080/'+s,timeout=10) as r:
        assert r.status==200 and r.read().decode()==expected[s],s
def start(cpus,threads,slots,container=True):
    env=dict(PHRUNNER_NATIVE_MYSQL='1',PHRUNNER_NATIVE_BATCH_RESET='1',PHRUNNER_PROXY_UPSTREAM='127.0.0.1:13306',
        PHRUNNER_PROXY_USER='bench',PHRUNNER_PROXY_DB='bench',PHRUNNER_PROXY_PASSWORD='bench-ci-only',PHRUNNER_PROXY_UPSTREAM_PASSWORD='bench-ci-only',PHRUNNER_PROXY_MAX=str(slots),
        PHRUNNER_BENCH_DSN='mysql:host=127.0.0.1;port=13306;dbname=bench;charset=utf8mb4',PHRUNNER_BENCH_USER='bench',PHRUNNER_BENCH_PASSWORD='bench-ci-only',PHRUNNER_BENCH_PERSISTENT='0',PHP_INI_SCAN_DIR='')
    run(['docker','update','--cpuset-cpus',cpus,'bench-db'])
    conf=ROOT/'pdo-control.toml'
    conf.write_text(f'[server]\nlisten = "127.0.0.1:18080"\nphp_threads = {threads}\nmax_inflight = 256\n[application]\nroot = "/app"\npublic = "public"\n[php]\nini = "/opt/phrunner/php.ini"\nentrypoints = ["/index.php"]\n')
    args=['docker','run','-d','--name','bench-app','--network','host','--cpuset-cpus='+cpus,'--memory=2g','-v',str(app)+':/app','-v',str(ROOT/'phrunner-bin')+':/opt/phrunner:ro','-v',str(conf)+':/etc/phrunner.toml:ro']
    for k,v in env.items():args+=['-e',f'{k}={v}']
    run(args+['bench-native','/opt/phrunner/phrunner','--config','/etc/phrunner.toml'])
    for _ in range(60):
        try:validate('user');return
        except (OSError,AssertionError):time.sleep(.25)
    raise RuntimeError('server readiness')
def stop(label,ok):
    sp.run(['docker','stop','-t','15','bench-app'],capture_output=True)
    log=sp.run(['docker','logs','bench-app'],capture_output=True,text=True)
    data=log.stdout+log.stderr
    (OUT/(label+'-server.log')).write_text(data)
    sp.run(['docker','rm','-f','bench-app'],capture_output=True)
    if ok:
        m=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',data)
        assert m and int(m[2])>0 and int(m[4])==0 and int(m[1])+int(m[2])==int(m[3]),label
        assert re.search(r'MYSQL_NATIVE_PHYSICAL leases=[1-9]\d*',data),label
def measure(label,cpus,s,wrk_threads,concurrency,strict):
    validate(s)
    args=['taskset','-c',cpus,'wrk','-t'+str(wrk_threads),'-c'+str(concurrency),'--latency','--timeout','10s']
    if strict:args+=['-s',str(ROOT/'scripts/wrk.lua')]
    url='http://127.0.0.1:18080/'+s
    tail=[url]+(['--','GET',expected[s]] if strict else [])
    run(args+['-d1s']+tail,stdout=sp.DEVNULL)
    raw=out(args+['-d3s']+tail)
    name=f'{label}-{s}-t{wrk_threads}-c{concurrency}-'+('strict' if strict else 'legacy')
    (OUT/(name+'.txt')).write_text(raw)
    assert 'Socket errors:' not in raw and not re.search(r'Non-2xx or 3xx responses: [1-9]',raw),raw
    if strict:
        m=re.search(r'BENCH_METRIC requests=(\d+) checked=(\d+) bad=(\d+)',raw)
        assert m and int(m[1])>0 and m[1]==m[2] and m[3]=='0',raw
    rate=re.search(r'Requests/sec:\s*([\d.]+)',raw)
    assert rate,raw
    validate(s)
    row=dict(config=label,endpoint=s,wrk_threads=wrk_threads,concurrency=concurrency,strict=strict,rps=float(rate[1]))
    print('PDO_CONTROL',json.dumps(row),flush=True)
    return row
assert len(os.sched_getaffinity(0))>=4
rows=[]
for rnd,configs in enumerate([[(4,4,4),(4,8,8),(2,8,8),(4,32,32)],[(4,32,32),(2,8,8),(4,8,8),(4,4,4)]],1):
    for count,threads,slots in configs:
        cpus='0,1,2,3' if count==4 else '0,1'
        label=f'r{rnd}-cpu{count}-php{threads}-pool{slots}'
        ok=False
        try:
            start(cpus,threads,slots)
            for scenario,workers,c,strict in [('user',4,25,False),('user',1,25,True),('__pdo_noinit',1,25,True),('__pdo',1,25,True),('user',4,50,True)]:
                rows.append(measure(label,cpus,scenario,workers,c,strict))
            ok=True
        finally:stop(label,ok)
assert len(rows)==40
(OUT/'pdo-control.json').write_text(json.dumps(rows,indent=2))
print('PDO_CONTROL_OK',len(rows),flush=True)
