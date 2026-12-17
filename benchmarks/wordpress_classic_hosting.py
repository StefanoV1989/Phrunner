#!/usr/bin/env python3
"""Same-runner stock WP hosting comparison; no snapshot or response cache."""
from contextlib import contextmanager, closing
from pathlib import Path
import base64
import difflib
import hashlib
import http.client
import json
import os
import re
import statistics
import subprocess as sp
import sys
import tempfile
import traceback
import uuid

from run_wordpress_comparison import POLICY, NGINX, FPM, MEM, DB, checked, budget, group_path, wait_ready, is_listening
from wordpress_metrics import docker_cgroup, run_http_sample

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"wordpress-hosting-results"
HOST="127.0.0.1:18080"
IMAGE="tensekai-wp-ref-fpm"
WORKLOADS=(("home","/"),("search","/?s=TensekaiFixture"))
PLUGIN=r"""<?php
add_action('template_redirect',static function(){
    if(!isset($_GET['tk_hosting_probe'])) return;
    $s=opcache_get_status(false);
    global $wp_query;
    $posts=array_map(static fn($p)=>[(int)$p->ID,$p->post_title,hash('sha256',$p->post_content)],$wp_query->posts);
    header('X-Tensekai-Hosting-Probe: '.base64_encode(json_encode([
        'php'=>PHP_VERSION,'zts'=>(bool)PHP_ZTS,'sapi'=>PHP_SAPI,
        'opcache'=>(bool)($s['opcache_enabled']??false),
        'jit'=>(bool)($s['jit']['on']??false),'jit_mode'=>ini_get('opcache.jit'),
        'jit_kind'=>$s['jit']['kind']??null,
        'realpath_limit'=>ini_get('realpath_cache_size'),'realpath_used'=>realpath_cache_size(),
        'workload'=>['posts'=>$posts,'home'=>is_home(),'search'=>is_search(),'query'=>get_search_query(false),'theme'=>get_stylesheet(),'user'=>get_current_user_id()],
    ])));
});
add_action('wp_loaded',static function(){
    if(isset($GLOBALS['tk_hosting_start'])) $GLOBALS['tk_hosting_boot']=hrtime(true);
});
add_action('template_redirect',static function(){
    if(isset($GLOBALS['tk_hosting_start'])) $GLOBALS['tk_hosting_render']=hrtime(true);
},-100);
add_action('shutdown',static function(){
    if(!isset($GLOBALS['tk_hosting_start'],$GLOBALS['tk_hosting_boot'],$GLOBALS['tk_hosting_render'])) return;
    global $wpdb;
    $now=hrtime(true);
    $queries=$wpdb->queries??[];
    $db=0.0;
    foreach($queries as $row) $db+=(float)$row[1];
    error_log('TENSEKAI_HOSTING_PHASE '.json_encode([
        'bootstrap_ms'=>($GLOBALS['tk_hosting_boot']-$GLOBALS['tk_hosting_start'])/1e6,
        'render_to_shutdown_ms'=>($now-$GLOBALS['tk_hosting_render'])/1e6,
        'total_to_shutdown_ms'=>($now-$GLOBALS['tk_hosting_start'])/1e6,
        'query_ms'=>$db*1000,'queries'=>count($queries),
    ]));
},PHP_INT_MAX);
"""

# Reviewed all 16 mismatches in run 50081399547: exactly the
# redundant same-origin DNS-prefetch on the disposable numeric loopback host.
# No other markup, text, attributes, scripts or links are normalized.
LOOPBACK_HINT=b"<link rel='dns-prefetch' href='//127.0.0.1' />\n"
def comparable_html(body):
    count=body.count(LOOPBACK_HINT)
    assert count<=1,"duplicate loopback DNS hint"
    if count:
        assert body.index(LOOPBACK_HINT)<body.index(b"</head>"),"DNS hint not in head"
    return body.replace(LOOPBACK_HINT,b"",1)

def policy(cache,jit):
    assert cache in ("0","4M") and jit in ("tracing","function","disable")
    return (POLICY.replace("realpath_cache_size=0",f"realpath_cache_size={cache}")
                  .replace("opcache.jit=tracing",f"opcache.jit={jit}")
                  .replace("opcache.jit_buffer_size=128M","opcache.jit_buffer_size="+("0" if jit=="disable" else "128M"))
            +"mysqli.allow_persistent=0\n")

def request_http(path,probe=False,body=False):
    if probe:path+=("&" if "?" in path else "?")+"tk_hosting_probe=1"
    with closing(http.client.HTTPConnection("127.0.0.1",18080,timeout=30)) as conn:
        conn.request("GET",path,headers={"Connection":"close"})
        r=conn.getresponse()
        data=r.read(262145)
        assert r.status==200 and len(data)<=262144 and b"TensekaiFixture" in data,(path,r.status,len(data))
        assert r.getheader("Content-Type","").lower().startswith("text/html")
        assert r.getheader("X-Tensekai-Boot") is None,"not Classic"
        if probe:
            encoded=r.getheader("X-Tensekai-Hosting-Probe")
            assert encoded,"missing HTTP runtime evidence"
            return json.loads(base64.b64decode(encoded))
        return data if body else hashlib.sha256(data).hexdigest()

def verify(mode,cache,jit):
    p=request_http("/",True)
    assert p["php"]=="8.5.13" and p["opcache"] and p["zts"]==(mode!="fpm"),p
    assert p["jit"]==(jit!="disable"),p
    if jit=="tracing":assert p["jit_kind"]==5,p
    if jit=="function":assert p["jit_kind"]==0 or p["jit_mode"]=="function",p
    assert str(p["realpath_limit"]).lower()==cache.lower(),p
    return p

@contextmanager
def native(root,out,binary,ini,cpus):
    config=root/"classic.toml"
    config.write_text('[server]\nlisten="127.0.0.1:18080"\nphp_threads=4\n'
                      f'[application]\nroot={json.dumps(str(root))}\npublic="public"\n'
                      f'[php]\nini={json.dumps(str(ini))}\npersistent=false\npersistent_auto=false\nentrypoints=["/index.php","/wp-login.php"]\n')
    unit="tensekai-hosting-"+uuid.uuid4().hex[:12]+".service"
    args=["sudo","systemd-run","--quiet","--wait","--collect","--pipe","--unit",unit,
          "--uid",str(os.getuid()),"--gid",str(os.getgid()),"--working-directory",str(ROOT),
          "-p","AllowedCPUs="+",".join(map(str,cpus)),"-p",f"MemoryMax={MEM}","-p","MemorySwapMax=0",
          "-p","KillMode=control-group","--setenv=GITHUB_ACTIONS=true","--setenv=PHP_INI_SCAN_DIR=",
          str(binary),"--config",str(config)]
    logpath=out/"server.log"
    with logpath.open("w") as log:
        proc=sp.Popen(args,stdout=log,stderr=sp.STDOUT)
        try:
            def live():
                if proc.poll() is not None:raise RuntimeError(logpath.read_text())
                return is_listening()
            wait_ready(live,wait_seconds=30)
            scope=checked("systemctl","show","-p","ControlGroup","--value",unit)
            yield group_path(scope)
        finally:
            if proc.poll() is None:
                sp.run(["sudo","systemctl","kill","--signal=SIGTERM",unit],check=False,timeout=10)
                try:proc.wait(timeout=30)
                except sp.TimeoutExpired:
                    sp.run(["sudo","systemctl","stop",unit],check=False,timeout=15)
                    proc.kill();proc.wait();raise
            if proc.returncode:print(logpath.read_text(errors="replace")[-12000:],flush=True)
    assert proc.returncode==0,logpath.read_text()

@contextmanager
def fpm(public,out,ini,cpus):
    name="tensekai-hosting-fpm-"+uuid.uuid4().hex[:12]
    (out/"nginx.conf").write_text(NGINX)
    (out/"fpm.conf").write_text(FPM)
    cmd=["docker","run","--detach","--name",name,"--network","host",
         "--cpuset-cpus",",".join(map(str,cpus)),"--memory",str(MEM),"--memory-swap",str(MEM),
         "-v",f"{public}:/wp:ro","-v",f"{ini}:/usr/local/etc/php/conf.d/zzzz-tensekai.ini:ro",
         "-v",f"{out/'nginx.conf'}:/etc/nginx/nginx.conf:ro",
         "-v",f"{out/'fpm.conf'}:/usr/local/etc/php-fpm.d/zzzz-benchmark.conf:ro",IMAGE]
    try:
        checked(*cmd)
        def live():
            if checked("docker","inspect","-f","{{.State.Status}}",name)!="running":
                raise RuntimeError("FPM container exited")
            return is_listening()
        wait_ready(live)
        yield docker_cgroup(name)
    finally:
        with (out/"container.log").open("w") as log:
            sp.run(["docker","logs","--tail","1000",name],stdout=log,stderr=sp.STDOUT,timeout=10,check=False)
        sp.run(["docker","rm","-f",name],stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=15,check=False)

def cases(screen):
    if screen=="policy":
        return [(mode,cache,jit) for cache,jit in (("0","tracing"),("4M","tracing"),("4M","disable"),("4M","function")) for mode in ("classic","fpm")]
    assert screen=="compiler"
    return [(mode,"4M","tracing") for mode in ("classic","optimized","fpm")]

def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.getuid()!=0
    screen=sys.argv[1]
    baseline=Path(os.environ["TENSEKAI_BASELINE"]).resolve(strict=True)
    binaries={"classic":baseline}
    if screen=="compiler":binaries["optimized"]=Path(os.environ["TENSEKAI_OPTIMIZED"]).resolve(strict=True)
    php=ROOT/".build/php/bin/php"
    OUT.mkdir(exist_ok=True)
    cpus=sorted(os.sched_getaffinity(0))[:4]
    assert len(cpus)==4
    cpuarg=",".join(map(str,cpus))
    data={"scope":screen,"samples":[],"evidence":{},"failures":[],"cpus":cpus,"response_parity":{},"qualified_for_publication":False}
    def save():(OUT/"comparison.json").write_text(json.dumps(data,indent=2))
    with tempfile.TemporaryDirectory(prefix="tensekai-hosting-") as tmp:
        root=Path(tmp);public=root/"public"
        try:
            sp.run([sys.executable,str(ROOT/"experiments/isekai-memory/wordpress-fixture.py"),str(public),str(php),str(OUT)],check=True,timeout=250)
            (public/"wp-content/mu-plugins").mkdir(exist_ok=True)
            (public/"wp-content/mu-plugins/tensekai-ci-hosting.php").write_text(PLUGIN)
            config_php=public/"wp-config.php"
            original=config_php.read_text()
            before="require_once ABSPATH.'wp-settings.php';"
            assert original.count(before)==1
            config_php.write_text(original.replace(before,"if(isset($_GET['tk_hosting_probe'])) { $GLOBALS['tk_hosting_start']=hrtime(true); define('SAVEQUERIES',true); }\n"+before))
            checked("docker","update","--cpuset-cpus",cpuarg,"--memory",str(MEM),"--memory-swap",str(MEM),DB)
            dbgroup=docker_cgroup(DB);budget(dbgroup,cpus)
            fingerprints={}
            reference_bodies={}
            identities={}
            arms=cases(screen)
            for repeat,order in enumerate((arms,arms[::-1])):
                for mode,cache,jit in order:
                    name=f"{repeat}-{mode}-cache{cache}-jit{jit}"
                    out=OUT/name;out.mkdir();ini=out/"php.ini";ini.write_text(policy(cache,jit))
                    assert not is_listening()
                    try:
                        ctx=fpm(public,out,ini,cpus) if mode=="fpm" else native(root,out,binaries[mode],ini,cpus)
                        with ctx as group:
                            data["evidence"][name]={"runtime":verify(mode,cache,jit),"budget":budget(group,cpus)}
                            for label,path in WORKLOADS:
                                body=request_http(path,body=True)
                                digest=hashlib.sha256(body).hexdigest()
                                # Exact equality within a runtime arm remains mandatory.
                                key=(mode,label)
                                assert fingerprints.setdefault(key,digest)==digest,"same-runtime response drift"
                                (out/f"{label}.html").write_bytes(body)
                                proof=request_http(path,True)["workload"]
                                assert {p[1] for p in proof["posts"] if p[1].startswith("TensekaiFixture ")}=={f"TensekaiFixture {i}" for i in range(3)} and proof["user"]==0,proof
                                if label=="search":assert len(proof["posts"])==3,proof
                                assert proof["search"]==(label=="search") and proof["home"]==(label=="home"),proof
                                assert identities.setdefault(label,proof)==proof,"WordPress query/theme/identity mismatch"
                                reference=reference_bodies.setdefault(label,body)
                                exact=body==reference
                                data["response_parity"][name+":"+label]={"exact":exact,"equivalent":comparable_html(body)==comparable_html(reference),"workload_identity":proof,"sha256":digest,"bytes":len(body)}
                                if not exact:
                                    # Do not discard valid diagnostic measurements, but never
                                    # publish a speedup until the raw difference is reviewed.
                                    diff="".join(difflib.unified_diff(reference.decode("utf-8","replace").splitlines(keepends=True),body.decode("utf-8","replace").splitlines(keepends=True),fromfile="reference",tofile=name))
                                    (out/f"{label}-parity.diff").write_text(diff)
                                    offset=next((i for i,(a,b) in enumerate(zip(reference,body)) if a!=b),min(len(reference),len(body)))
                                    print(f"::warning::{name}/{label}: raw HTML mismatch at byte {offset}; equivalent after reviewed loopback hint={comparable_html(body)==comparable_html(reference)}. Reference {reference[max(0,offset-100):offset+200]!r}; observed {body[max(0,offset-100):offset+200]!r}",flush=True)
                                for _ in range(3):request_http(path,True)
                                for clients in (1,64):
                                    # Warm serially; avoid carrying outstanding load into a sample.
                                    params=dict(url=f"http://{HOST}"+path,host=HOST,marker="TensekaiFixture",status=200,
                                                clients=clients,load_cpus=cpuarg,runtime_groups=(group,),db_group=dbgroup,
                                                expected_route="classic" if mode!="fpm" else "unchecked")
                                    run_http_sample(**dict(params,clients=1),seconds=2,raw_log=out/f"{label}-c{clients}-warm.txt")
                                    row=run_http_sample(**params,seconds=5,raw_log=out/f"{label}-c{clients}.txt")
                                    assert request_http(path)==digest
                                    data["samples"].append(dict(repeat=repeat,mode=mode,cache=cache,jit=jit,load=label,concurrency=clients,**row))
                                    save()
                        assert not is_listening()
                        logs=(out/("container.log" if mode=="fpm" else "server.log")).read_text(errors="replace")
                        phases=[json.loads(m) for m in re.findall(r"TENSEKAI_HOSTING_PHASE (\{[^}\n]+\})",logs)]
                        data["evidence"][name]["wp_diagnostic"]=phases
                        if phases:
                            print("HOSTING_PHASE",name,json.dumps({k:statistics.median(x[k] for x in phases) for k in phases[0]}),flush=True)
                        else:print("::warning::No diagnostic phase logs for "+name,flush=True)
                        save()
                    except Exception as exc:
                        data["failures"].append({"arm":name,"reason":repr(exc)})
                        save()
                        traceback.print_exc()
                        print(f"::error::{name}: {exc}",flush=True)
                        # Do not mix invalid arms or claim a victory with missing qualification.
                        if is_listening():raise
            for mode,cache,jit in arms:
                for label,_ in WORKLOADS:
                    for c in (1,64):
                        rows=[r for r in data["samples"] if (r["mode"],r["cache"],r["jit"],r["load"],r["concurrency"])==(mode,cache,jit,label,c)]
                        if len(rows)==2:
                            print(f"HOSTING {mode} cache={cache} jit={jit} {label} C{c} rps={statistics.median(r['rps'] for r in rows):.2f}",flush=True)
            assert not data["failures"],data["failures"]
            assert len(data["samples"])==len(arms)*2*len(WORKLOADS)*2
            data["qualified_for_publication"]=all(p["equivalent"] for p in data["response_parity"].values())
            save()
            print("TENSEKAI_WP_HOSTING_QUALIFIED" if data["qualified_for_publication"] else "TENSEKAI_WP_HOSTING_DIAGNOSTIC_COMPLETE_RAW_PARITY_PENDING",flush=True)
        finally:
            sp.run(["docker","rm","-f",DB],check=False,capture_output=True,timeout=20)

if __name__=="__main__":main()
