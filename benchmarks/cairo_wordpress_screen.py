#!/usr/bin/env python3
"""Bounded matched classic screening; deliberately not a persistent adapter claim."""
import argparse, hashlib, json, os, pathlib, re, subprocess as sp, time, urllib.request

p=argparse.ArgumentParser()
p.add_argument('--app', choices=['plain','wordpress'],required=True)
p.add_argument('--work',type=pathlib.Path,required=True)
p.add_argument('--output',type=pathlib.Path,required=True)
a=p.parse_args()
work=a.work.resolve(); output=a.output.resolve(); output.mkdir(parents=True,exist_ok=True)
root=work/'app'; public=root/'public'; public.mkdir(parents=True,exist_ok=True)
binpath=work/'bin'; cfg=work/'config'; cfg.mkdir(exist_ok=True)
name='saker-cairo-screen'; db='saker-cairo-screen-db'
port=18080; url=f'http://127.0.0.1:{port}'
cores=sorted(os.sched_getaffinity(0)); assert len(cores)>=2
server_cpus=','.join(map(str,cores[:2])); load_cpus=','.join(map(str,cores[2:] or cores))
workers=8
def run(cmd,**kw): return sp.run(list(map(str,cmd)),check=True,text=True,**kw)
def capture(cmd): return run(cmd,capture_output=True).stdout
def rm(n): sp.run(['docker','rm','-f',n],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
def write(p,s): p.write_text(s); return p
def wait():
    for _ in range(120):
        try:
            with urllib.request.urlopen(url+'/?saker_ready=1',timeout=2) as r:
                if r.status==200:return
        except Exception:time.sleep(.5)
    raise RuntimeError('HTTP readiness failed')
def get(path,marker):
    with urllib.request.urlopen(url+path,timeout=15) as r:
        body=r.read()
        assert r.status==200 and marker.encode() in body, (path,r.status,body[:300])
        return hashlib.sha256(body).hexdigest()
def prepare():
    if a.app=='plain':
        write(public/'index.php',"""<?php
header('Content-Type: application/json');
echo json_encode(['ok'=>true,'value'=>array_sum(range(1,100))]);
""")
        return [('/','"value":5050')]
    run(['curl','-fSL','--retry','3','https://wordpress.org/wordpress-7.2.tar.gz','-o',work/'wordpress.tar.gz'])
    (output/'wordpress-sha256.txt').write_text(hashlib.sha256((work/'wordpress.tar.gz').read_bytes()).hexdigest()+'\n')
    run(['tar','-xzf',work/'wordpress.tar.gz','--strip-components=1','-C',public])
    rm(db)
    run(['docker','run','-d','--name',db,'--network','host','--memory=2g','-e','MYSQL_ROOT_PASSWORD=saker-ci-root-only','-e','MYSQL_DATABASE=wordpress','-e','MYSQL_USER=wordpress','-e','MYSQL_PASSWORD=saker-ci-wp-only','mysql:8.4','--bind-address=127.0.0.1','--port=13306','--mysqlx=OFF'])
    for _ in range(90):
        q=sp.run(['docker','exec',db,'mysql','-h127.0.0.1','-P13306','-uwordpress','-psaker-ci-wp-only','wordpress','-e','SELECT 1'],capture_output=True)
        if q.returncode==0:break
        time.sleep(1)
    else:raise RuntimeError('MySQL not ready')
    (output/'db-version-durability.txt').write_text(capture(['docker','exec',db,'mysql','-N','-uroot','-psaker-ci-root-only','-e','SELECT VERSION(),@@innodb_flush_log_at_trx_commit,@@sync_binlog']))
    write(public/'wp-config.php',"""<?php
define('DB_NAME','wordpress');
define('DB_USER','wordpress');
define('DB_PASSWORD','saker-ci-wp-only');
define('DB_HOST','127.0.0.1:13306');
define('DB_CHARSET','utf8mb4');
define('DB_COLLATE','');
define('WP_HOME','http://127.0.0.1:18080');
define('WP_SITEURL',WP_HOME);
define('DISABLE_WP_CRON',true);
define('AUTOMATIC_UPDATER_DISABLED',true);
define('WP_DEBUG',false);
$table_prefix='wp_';
if (!defined('ABSPATH')) define('ABSPATH',__DIR__.'/');
require_once ABSPATH.'wp-settings.php';
""")
    seed=write(root/'seed.php',"""<?php
define('WP_INSTALLING',true);
$_SERVER['HTTP_HOST']='127.0.0.1:18080';
$_SERVER['REQUEST_URI']='/';
require __DIR__.'/public/wp-load.php';
require_once ABSPATH.'wp-admin/includes/upgrade.php';
wp_install('Saker Fixture','fixtureadmin','fixture@example.invalid',false,'','fixture-password-ci-only');
for ($i=0;$i<30;$i++) {
    $id=wp_insert_post(['post_title'=>'SakerFixture Article '.$i,'post_content'=>str_repeat('SakerFixture body ',60),'post_status'=>'publish','post_type'=>'post'],true);
    if (is_wp_error($id)||!$id) throw new RuntimeException('seed failed');
}
echo 'WP_SEED_OK';
""")
    try:
        result=capture(['docker','run','--rm','--network','host','-v',f'{root}:/app','--entrypoint','php','saker-screen-fpm','/app/seed.php'])
        assert 'WP_SEED_OK' in result,result
        (output/'wp-seed.txt').write_text(result)
    finally:seed.unlink()
    return [('/','SakerFixture'),('/?s=SakerFixture','SakerFixture'),('/?rest_route=/wp/v2/posts','SakerFixture'),('/wp-login.php','user_login')]

def launch(mode):
    rm(name)
    common=['docker','run','-d','--name',name,'--network','host','--cpuset-cpus='+server_cpus,'--memory=2g','--pids-limit=512','-v',f'{root}:/app','-v',f'{cfg}:/screen:ro']
    if mode=='saker':
        run(common+['-v',f'{binpath}:/opt/phrunner:ro','saker-competitive-native','/opt/phrunner/phrunner','--config','/screen/saker.toml'],capture_output=True)
    elif mode=='cairo':
        run(common+['-v',f'{binpath}:/opt/phrunner:ro','saker-competitive-native','/opt/phrunner/cairo','serve','/app/public','--listen','127.0.0.1:18080','--threads',str(workers),'--php-ini','/screen/common.ini'],capture_output=True)
    elif mode=='franken':
        run(common+['-v',f'{cfg}/Caddyfile:/etc/caddy/Caddyfile:ro','saker-screen-franken'],capture_output=True)
    else:
        run(common+['-v',f'{cfg}/fpm.conf:/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro','-v',f'{cfg}/nginx.conf:/etc/nginx/nginx.conf:ro','saker-screen-fpm'],capture_output=True)
    wait()
def config():
    ini=(binpath/'php.ini').read_text().replace('opcache.validate_timestamps=1','opcache.validate_timestamps=0')
    write(cfg/'common.ini',ini+'\nopcache.jit_buffer_size=0\n')
    entries=['/index.php']+(['/wp-login.php'] if a.app=='wordpress' else [])
    write(cfg/'saker.toml',f'[server]\nlisten="127.0.0.1:18080"\nphp_threads={workers}\nmax_inflight=256\n[application]\nroot="/app"\npublic="public"\n[php]\nini="/screen/common.ini"\nentrypoints={json.dumps(entries)}\n')
    write(cfg/'Caddyfile',f'{{\n auto_https off\n admin off\n frankenphp {{\n num_threads {workers}\n max_threads {workers}\n }}\n}}\nhttp://127.0.0.1:18080 {{\n root * /app/public\n php_server\n}}\n')
    write(cfg/'fpm.conf',f'[www]\nlisten=127.0.0.1:19000\npm=static\npm.max_children={workers}\npm.max_requests=0\nclear_env=no\ncatch_workers_output=yes\naccess.log=/dev/null\n')
    write(cfg/'nginx.conf',"""user www-data;
worker_processes 2;
error_log stderr warn;
pid /tmp/nginx-bench.pid;
events { worker_connections 1024; }
http {
 access_log off;
 server {
 listen 127.0.0.1:18080;
 root /app/public;
 index index.php;
 location / { try_files $uri $uri/ /index.php?$query_string; }
 location ~ \.php$ {
 try_files $uri =404;
 include /etc/nginx/fastcgi_params;
 fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
 fastcgi_pass 127.0.0.1:19000;
 }
 }
}
""")
def bench(path,marker,c,seconds,log):
    lua=write(cfg/'check.lua',"""local threads={}
function setup(t) table.insert(threads,t) end
function init(args) bad=0; good=0 end
function response(status,headers,body)
 if status ~= 200 or not string.find(body, """+json.dumps(marker)+""", 1, true) then bad=bad+1 else good=good+1 end
end
function done(summary,latency,requests)
 local b=0; local g=0
 for _,t in ipairs(threads) do b=b+(t:get('bad') or 0); g=g+(t:get('good') or 0) end
 io.write(string.format('CHECKED good=%d bad=%d p99_us=%f\\n',g,b,latency:percentile(99)))
end
""")
    text=capture(['taskset','-c',load_cpus,'wrk','--latency','-t',str(min(2,c)),'-c',str(c),'-d',f'{seconds}s','--timeout','5s','-s',lua,url+path])
    log.write_text(text)
    m=re.search(r'CHECKED good=(\d+) bad=(\d+) p99_us=([0-9.]+)',text); r=re.search(r'Requests/sec:\s+([0-9.]+)',text)
    assert m and r and int(m[1])>0 and int(m[2])==0 and 'Socket errors:' not in text and 'Non-2xx or 3xx responses:' not in text,text
    return {'rps':float(r[1]),'p99_us':float(m[3]),'verified_responses':int(m[1])}
results=[]; failures=[]
try:
    config(); cases=prepare()
    versions={}
    for mode,cmd in {
        'saker':['docker','run','--rm','-v',f'{binpath}:/opt/phrunner:ro','saker-competitive-native','/opt/phrunner/phrunner','--help'],
        'cairo':['docker','run','--rm','-v',f'{binpath}:/opt/phrunner:ro','saker-competitive-native','/opt/phrunner/cairo','php','-v'],
        'fpm':['docker','run','--rm','--entrypoint','php','saker-screen-fpm','-v'],
        'franken':['docker','run','--rm','--entrypoint','frankenphp','saker-screen-franken','php-cli','-v'],
    }.items():
        v=sp.run(cmd,text=True,capture_output=True);versions[mode]={'exit':v.returncode,'stdout':v.stdout,'stderr':v.stderr}
    (output/'environment.json').write_text(json.dumps({'commit':os.getenv('GITHUB_SHA'),'app':a.app,'workers':workers,'server_cpus':server_cpus,'load_cpus':load_cpus,'versions':versions,'binary_sha256':{n:hashlib.sha256((binpath/n).read_bytes()).hexdigest() for n in ['phrunner','cairo']},'images':capture(['docker','images','--digests']),'scope':'classic screening only, no persistent/DBPool/adapter claim'},indent=2))
    modes=['fpm','franken','cairo','saker']
    for repeat,order in enumerate([modes,list(reversed(modes))]):
        for mode in order:
            label=f'{repeat}-{mode}'
            try:
                launch(mode)
                for i,(path,marker) in enumerate(cases):
                    before=get(path,marker)
                    bench(path,marker,4,2,output/f'{label}-{i}-warm.log')
                    for c in [1,25,64]:
                        sample=bench(path,marker,c,4,output/f'{label}-{i}-c{c}.log')
                        results.append(dict(sample,mode=mode,repeat=repeat,path=path,concurrency=c,body_sha256=before))
                    get(path,marker)
                (output/f'{label}-stats.txt').write_text(capture(['docker','stats','--no-stream',name]))
            except Exception as e:
                failures.append({'mode':mode,'repeat':repeat,'error':str(e)})
                print('SCREEN_FAILED',label,e,flush=True)
            finally:
                log=sp.run(['docker','logs',name],text=True,capture_output=True)
                (output/f'{label}-server.log').write_text(log.stdout+log.stderr)
                rm(name)
                (output/'results.json').write_text(json.dumps({'samples':results,'failures':failures},indent=2))
finally:
    rm(name); rm(db)
if failures:raise SystemExit('Incomplete classic screen: inspect failures in results.json')
print('CLASSIC_SCREEN_OK',len(results))
