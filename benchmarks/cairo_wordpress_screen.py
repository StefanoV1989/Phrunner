#!/usr/bin/env python3
"""Bounded matched classic screening; deliberately not a persistent adapter claim."""
import argparse, hashlib, json, os, pathlib, re, shutil, subprocess as sp, time, urllib.request, urllib.error

p=argparse.ArgumentParser()
p.add_argument('--app', choices=['plain','wordpress','callback'],required=True)
p.add_argument('--work',type=pathlib.Path,required=True)
p.add_argument('--output',type=pathlib.Path,required=True)
p.add_argument('--wordpress-pool',action='store_true')
a=p.parse_args()
assert not a.wordpress_pool or a.app=='wordpress'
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
    last='no response'
    for i in range(60):
        try:
            with urllib.request.urlopen(url+'/',timeout=2) as r:
                if r.status==200:return
                last=f'HTTP {r.status}'
        except urllib.error.HTTPError as e:
            last=f'HTTP {e.code}: {e.read(400).decode(errors="replace")}'
        except Exception as e:
            last=repr(e)
        if i==0 or i==59:
            print('READINESS',last,flush=True)
        time.sleep(.5)
    diag=sp.run(['curl','-sS','-i','--max-time','5',url+'/'],capture_output=True,text=True)
    print('READINESS_HTTP',diag.stdout[:1600],diag.stderr[:400],flush=True)
    print('READINESS_DOCKER',sp.run(['docker','inspect','-f','{{.State.Status}} {{.State.ExitCode}}',name],capture_output=True,text=True).stdout,flush=True)
    raise RuntimeError('HTTP readiness failed: '+last)
def get(path,marker):
    with urllib.request.urlopen(url+path,timeout=15) as r:
        body=r.read()
        assert r.status==200 and marker.encode() in body, (path,r.status,body[:300])
        return hashlib.sha256(body).hexdigest()
def prepare():
    if a.app=='callback':
        shutil.copyfile(pathlib.Path(__file__).resolve().parents[1]/'compat/phrunner.php',root/'compat.php')
        write(root/'.phrunner-generation','callback-screen')
        write(public/'index.php',"""<?php
declare(strict_types=1);
require_once dirname(__DIR__).'/compat.php';
$boot=phrunner_run_once(static fn()=>bin2hex(random_bytes(16)));
phrunner_on_request(static function () use ($boot): void {
    header('Content-Type: application/json');
    $path=parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH);
    if ($path==='/__boot') { echo json_encode(['boot'=>$boot]); return; }
    if (str_starts_with($path,'/__identity/')) {
        echo json_encode(['identity'=>substr($path,12)]); return;
    }
    echo json_encode(['ok'=>true,'value'=>array_sum(range(1,100))]);
}, true);
""")
        write(root/'server.php',"""<?php
use Cairo\\App;
use Cairo\\Http\\{Request, Response};
$app=(new App())->threads((int)getenv('SCREEN_THREADS'))->concurrency(getenv('SCREEN_CONCURRENCY'));
$http=$app->http('127.0.0.1:18080');
$boot=bin2hex(random_bytes(16));
$http->get('/',static fn()=>Response::json(['ok'=>true,'value'=>array_sum(range(1,100))]));
$http->get('/__boot',static fn()=>Response::json(['boot'=>$boot]));
$http->get('/__identity/{id}',static fn(Request $r)=>Response::json(['identity'=>$r->param('id')]));
return $app;
""")
        return [('/','"value":5050')]
    if a.app=='plain':
        write(public/'index.php',"""<?php
header('Content-Type: application/json');
echo json_encode(['ok'=>true,'value'=>array_sum(range(1,100))]);
""")
        return [('/','"value":5050')]
    run(['curl','-fSL','--retry','3','https://wordpress.org/wordpress-7.2.tar.gz','-o',work/'wordpress.tar.gz'])
    (output/'wordpress-sha256.txt').write_text(hashlib.sha256((work/'wordpress.tar.gz').read_bytes()).hexdigest()+'\n')
    run(['tar','-xzf',work/'wordpress.tar.gz','--strip-components=1','-C',public])
    # Identical read-only fixture permissions for all runtime users, including
    # FPM's www-data; never depend on tar archive uid or the runner umask.
    root.chmod(0o755)
    public.chmod(0o755)
    for item in public.rglob('*'):
        if item.is_symlink(): raise RuntimeError('unexpected fixture symlink')
        item.chmod(0o755 if item.is_dir() else 0o644)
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
    if a.wordpress_pool:
        run(['docker','exec',db,'mysql','-h127.0.0.1','-P13306','-uwordpress','-psaker-ci-wp-only','wordpress','-e','CREATE TABLE saker_wp_pool_probe (id INT PRIMARY KEY) ENGINE=InnoDB'])
        write(public/'saker-ci-pool-probe.php',"""<?php
// Disposable CI fixture only. Never distribute as a WordPress plugin.
require __DIR__.'/wp-load.php';
global $wpdb;
header('Content-Type: application/json');
$row=$wpdb->get_row("SELECT CONNECTION_ID() AS backend, @saker_wp_marker AS marker, @@autocommit AS ac, DATABASE() AS db", ARRAY_A);
if (!$row || (int)$row['backend']<=0 || $row['marker']!==null || (int)$row['ac']!==1 || $row['db']!=='wordpress') {
    http_response_code(500); echo '{"clean":false}'; return;
}
if ((int)$wpdb->get_var('SELECT COUNT(*) FROM saker_wp_pool_probe')!==0) {
    http_response_code(500); echo '{"clean":false}'; return;
}
if (($_GET['dirty']??'')==='1') {
    foreach (["SET @saker_wp_marker='dirty'","START TRANSACTION","INSERT INTO saker_wp_pool_probe VALUES (1)"] as $sql) {
        if ($wpdb->query($sql)===false) { http_response_code(500); echo '{"dirty":false}'; return; }
    }
}
echo json_encode(['clean'=>true,'backend'=>(int)$row['backend']]);
""")
    return [('/','SakerFixture'),('/?s=SakerFixture','SakerFixture'),('/?rest_route=/wp/v2/posts','SakerFixture'),('/wp-login.php','user_login')]

def launch(mode,threads=workers):
    rm(name)
    config(threads,mode=='saker-callback')
    common=['docker','run','-d','--name',name,'--network','host','--cpuset-cpus='+server_cpus,'--memory=2g','--pids-limit=512','-v',f'{root}:/app','-v',f'{cfg}:/screen:ro']
    if mode in ('saker','saker-callback','saker-pool'):
        if mode=='saker-pool':
            pool={'PHRUNNER_NATIVE_MYSQL':'1','PHRUNNER_NATIVE_BATCH_RESET':'1','PHRUNNER_NATIVE_MYSQL_POLL_READ':'1','PHRUNNER_PROXY_UPSTREAM':'127.0.0.1:13306','PHRUNNER_PROXY_USER':'wordpress','PHRUNNER_PROXY_DB':'wordpress','PHRUNNER_PROXY_PASSWORD':'saker-ci-wp-only','PHRUNNER_PROXY_UPSTREAM_PASSWORD':'saker-ci-wp-only','PHRUNNER_PROXY_MAX':str(threads),'PHRUNNER_PROXY_PROFILE':'1'}
            for k,v in pool.items(): common+=['-e',k+'='+v]
        run(common+['-v',f'{binpath}:/opt/phrunner:ro','saker-competitive-native','/opt/phrunner/phrunner','--config','/screen/saker.toml'],capture_output=True)
    elif mode in ('cairo-isolated','cairo-fibers'):
        run(common+['-e',f'SCREEN_THREADS={threads}','-e','SCREEN_CONCURRENCY='+mode.removeprefix('cairo-'),'-v',f'{binpath}:/opt/phrunner:ro','saker-competitive-native','/opt/phrunner/cairo','serve','/app/server.php','--php-ini','/screen/common.ini'],capture_output=True)
    elif mode=='cairo':
        run(common+['-v',f'{binpath}:/opt/phrunner:ro','saker-competitive-native','/opt/phrunner/cairo','serve','/app/public','--listen','127.0.0.1:18080','--threads',str(workers),'--php-ini','/screen/common.ini'],capture_output=True)
    elif mode=='franken':
        run(common+['-v',f'{cfg}/Caddyfile:/etc/caddy/Caddyfile:ro','saker-screen-franken'],capture_output=True)
    else:
        run(common+['-v',f'{cfg}/fpm.conf:/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro','-v',f'{cfg}/nginx.conf:/etc/nginx/nginx.conf:ro','saker-screen-fpm'],capture_output=True)
    wait()
def config(threads=workers,persistent=False):
    ini=(binpath/'php.ini').read_text().replace('opcache.validate_timestamps=1','opcache.validate_timestamps=0')
    write(cfg/'common.ini',ini+'\nopcache.jit_buffer_size=0\n')
    entries=['/index.php']+(['/wp-login.php'] if a.app=='wordpress' else [])
    if a.wordpress_pool and (public/'saker-ci-pool-probe.php').exists(): entries+=['/saker-ci-pool-probe.php']
    write(cfg/'saker.toml',f'[server]\nlisten="127.0.0.1:18080"\nphp_threads={threads}\nmax_inflight=256\n[application]\nroot="/app"\npublic="public"\n[php]\nini="/screen/common.ini"\nentrypoints={json.dumps(entries)}\npersistent={str(persistent).lower()}\n')
    write(cfg/'Caddyfile',f'{{\n auto_https off\n admin off\n frankenphp {{\n num_threads {workers}\n max_threads {workers}\n }}\n}}\nhttp://127.0.0.1:18080 {{\n root * /app/public\n php_server\n}}\n')
    write(cfg/'fpm.conf',f'[www]\nlisten=127.0.0.1:19000\npm=static\npm.max_children={workers}\npm.max_requests=0\nclear_env=no\ncatch_workers_output=yes\naccess.log=/dev/null\n')
    write(cfg/'nginx.conf',r"""user www-data;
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
 location = / { rewrite ^ /index.php last; }
 location / { try_files $uri $uri/ /index.php?$query_string; }
 location ~ \.php$ {
 try_files $uri =404;
 include /etc/nginx/fastcgi_params;
 fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
 fastcgi_param HTTP_HOST $http_host;
 fastcgi_param HTTP_AUTHORIZATION $http_authorization;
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
def pool_stop(label):
    run(['docker','stop','-t','15',name],capture_output=True)
    log=capture(['docker','logs',name])
    # Docker may route native diagnostics through stderr.
    p=sp.run(['docker','logs',name],capture_output=True,text=True)
    log=p.stdout+p.stderr
    (output/(label+'-pool.log')).write_text(log)
    m=re.search(r'MYSQL_NATIVE_STATS created=(\d+) reused=(\d+) reset=(\d+) discarded=(\d+) drained=true',log)
    leases=re.search(r'MYSQL_NATIVE_PHYSICAL leases=(\d+)',log)
    assert m and leases and int(m[2])>0 and int(m[3])>=int(m[2]) and int(m[4])==0 and int(leases[1])>0,'native mysqli physical reuse/drain not proven'
    return dict(created=int(m[1]),reused=int(m[2]),reset=int(m[3]),discarded=int(m[4]),leases=int(leases[1]),drained=True)

def wordpress_pool_acceptance():
    launch('saker-pool',1)
    try:
        ids=[]
        for dirty in [1,0,1,0,1,0]:
            with urllib.request.urlopen(url+'/saker-ci-pool-probe.php?dirty='+str(dirty),timeout=15) as res:
                data=json.load(res)
                assert data['clean'] is True
                ids.append(data['backend'])
        assert len(set(ids))==1,('physical backend changed',ids)
        stats=pool_stop('wpdb-acceptance')
        (output/'wpdb-acceptance.json').write_text(json.dumps(dict(backend=ids[0],checks=len(ids),pool=stats),indent=2))
        print('WORDPRESS_WPDB_POOL_OK',stats,flush=True)
    finally:rm(name)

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
    (output/'environment.json').write_text(json.dumps({'commit':os.getenv('GITHUB_SHA'),'app':a.app,'workers':workers,'server_cpus':server_cpus,'load_cpus':load_cpus,'versions':versions,'binary_sha256':{n:hashlib.sha256((binpath/n).read_bytes()).hexdigest() for n in ['phrunner','cairo']},'images':capture(['docker','images','--digests']),'scope':'WordPress mysqli native pool acceptance and paired classic direct/pool, no warm adapter claim' if a.wordpress_pool else ('synthetic persistent handler screening, not a framework adapter claim' if a.app=='callback' else 'classic screening only, no persistent/DBPool/adapter claim')},indent=2))
    modes=['saker-callback','cairo-isolated','cairo-fibers'] if a.app=='callback' else ['fpm','franken','cairo','saker']
    if a.wordpress_pool:
        wordpress_pool_acceptance()
        # Exclude the diagnostic script from timed workload; its code is
        # never distributed and no WordPress core file is changed.
        (public/'saker-ci-pool-probe.php').unlink()
        modes=['saker','saker-pool']
    if a.app=='callback':
        for mode in modes:
            try:
                launch(mode,1)
                boots=[get('/__boot','"boot"') for _ in range(6)]
                assert len(set(boots))==1,(mode,'no persistent boot reuse')
                for identity in ['A','B','A','B']:
                    get('/__identity/'+identity,'"identity":"'+identity+'"')
                print('CALLBACK_REUSE_OK',mode,flush=True)
            finally:
                log=sp.run(['docker','logs',name],text=True,capture_output=True)
                (output/(mode+'-reuse.log')).write_text(log.stdout+log.stderr)
                rm(name)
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
                if mode=='saker-pool':
                    stats=pool_stop(label)
                    (output/(label+'-pool.json')).write_text(json.dumps(stats,indent=2))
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
print('SCREEN_OK',a.app,len(results))
