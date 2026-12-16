#!/usr/bin/env python3
"""N2 exact-copy screening + Z0/F0 causal profiles; no invasive Z1 yet."""
import json,os,pathlib,statistics,subprocess,sys
from f0_profile import patched
probe,binary,php,app,suite,out=sys.argv[1:]
php=str(pathlib.Path(php).resolve())
out=pathlib.Path(out);out.mkdir(parents=True,exist_ok=True)
here=pathlib.Path(__file__).resolve().parent
base={k:v for k,v in os.environ.items() if not k.startswith('TENSEI_')}
status={}
def run(label,cmd,env,timeout=240):
    folder=out/label;folder.mkdir(parents=True,exist_ok=True)
    with (folder/'run.log').open('w') as f:
        r=subprocess.run(cmd,env=dict(base,**{k:str(v) for k,v in env.items()}),stdout=f,stderr=subprocess.STDOUT,timeout=timeout)
    ok=r.returncode==0
    data=(folder/'run.log').read_text(errors='replace')
    for line in data.splitlines():
        if any(x in line for x in ('TENSEI_HTTP_SAMPLE','TENSEI_PREFIX_PROFILE','TENSEI_MAP_PROFILE','TENSEI_MM_BIN','TENSEI_MM_DENSITY','TENSEI_Z1_SEAL','TENSEI_Z1_DIRTY','TENSEI_F0 ','TENSEI_EPOCH_SYNTHETIC_OK','TENSEI_HTTP_GATE_ONLY_OK','ISEKAI_MEMORY_FAIL','AssertionError','TENSEI_PHP_DETAIL')):
            print(label,line,flush=True)
    if not ok:print(data[-20000:],flush=True)
    status[label]=ok;(out/'status.json').write_text(json.dumps(status,indent=2))
    print('TENSEI_NEXT_STATUS',label,ok,flush=True)
    return ok
def syn(label,k,copy,owners,worlds,extra=None):
    return run(label,[probe,str(worlds),'1024',str(owners)],dict(USE_ZEND_ALLOC=1,TENSEI_RESET_MODE='tracked-verified',TENSEI_TRACKED_EPOCH=k,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_MAP_COPY=copy,**(extra or {})))
def http(label,extra=None,gate=False,owners=4,order=0,seconds=5,diag=False):
    env=dict(TENSEI_RESET_MODE='tracked-verified' if gate else 'tracked',TENSEI_TRACKED_EPOCH=128,TENSEI_NATIVE_PREFIX='all',TENSEI_SCAN_VEC=128,TENSEI_NEUTRAL_BOOT=1,TENSEI_OWNERS=owners,TENSEI_REPEATS=1,TENSEI_SECONDS=seconds,TENSEI_ORDER=order)
    if diag:
        for k in ('TENSEI_TRACKED_EPOCH','TENSEI_NATIVE_PREFIX'):env.pop(k)
        env.update(TENSEI_RESET_MODE='warm-diagnostic',TENSEI_DIAG_COST=0,TENSEI_NEUTRAL_CORPUS=1)
    if gate:env['TENSEI_GATE_ONLY']=1
    env.update(extra or {})
    return run(label,['python3','-u',str(here/'http-client.py'),binary,php,app,suite,str(out/label)],env)
# Z1c screen: exact equality only, no skipped unequal bytes.
if os.environ.get('TENSEI_FULL_REGRESSION')!='1':
    arms={'control':{},'exact':dict(TENSEI_MM_EXACT=1),'split':dict(TENSEI_MM_SPLIT=1),'both':dict(TENSEI_MM_SPLIT=1,TENSEI_MM_EXACT=1)}
    for k in (1,8,32,64,128):
        for o in (1,4):
            for arm in ('exact','both'):
                extra=arms[arm]
                if not syn(f'z1c-syn-{arm}-{k}-{o}',k,'full',o,o,extra):raise SystemExit('Z1c synthetic gate failed')
                if not http(f'z1c-http-{arm}-{k}-{o}',dict(extra,TENSEI_TRACKED_EPOCH=k),True,o):raise SystemExit('Z1c HTTP gate failed')
    raw=[]
    names=list(arms)
    for rep in range(8):
        order=[0,1,3,2]
        order=[(i+rep)%4 for i in order]
        if rep>=4:order.reverse()
        block={}
        for i in order:
            arm=names[i];label=f'z1c-{rep}-{arm}'
            if not http(label,arms[arm],order=rep%2,seconds=10):raise SystemExit('Z1c benchmark failed')
            block[arm]=json.loads((out/label/'samples.json').read_text())
        raw.append(block)
    report={}
    for arm in names[1:]:
        report[arm]={}
        for c in (1,64):
            pairs=[(next(x for x in b[arm] if x['concurrency']==c),next(x for x in b['control'] if x['concurrency']==c)) for b in raw]
            report[arm][str(c)]={m:statistics.median(a[m]/b[m] for a,b in pairs) for m in ('rps','cpu_us_per_response','p99_ms')}
    (out/'z1c-raw.json').write_text(json.dumps(raw,indent=2))
    (out/'z1c-summary.json').write_text(json.dumps(report,indent=2))
    print('TENSEI_Z1C_SUMMARY',json.dumps(report),flush=True)
    sys.exit(0)
# Retain full-byte per-request gate, every K. Compare on same patched SDK.
valid=[]
for mode in ('full','equal','block256','block4096'):
    checks=[]
    for k in (1,8,32,64,128):
        for owners,worlds in ((1,1),(4,4)):
            checks.append(syn(f'syn-{mode}-k{k}-{owners}x{worlds}',k,mode,owners,worlds))
        for o in (1,4):
            checks.append(http(f'gate-{mode}-k{k}-{o}',dict(TENSEI_MAP_COPY=mode,TENSEI_TRACKED_EPOCH=k),True,o))
    if all(checks):valid.append(mode)
if 'full' not in valid:raise SystemExit('control failed')
# Confirm observer path in native tests, with no allocator semantic changes.
if not syn('z0-synthetic',32,'full',4,4,dict(TENSEI_MM_CENSUS=1,TENSEI_MAP_CENSUS=1)):raise SystemExit('allocator census synthetic failed')
for o in (1,4):
    http(f'n2-census-{o}',dict(TENSEI_MAP_CENSUS=1,TENSEI_SCAN_DETAIL=1,TENSEI_DETAIL=1),owners=o)
    for k in (1,32,128):
        http(f'z0-k{k}-{o}',dict(TENSEI_TRACKED_EPOCH=k,TENSEI_MM_CENSUS=1,TENSEI_MAP_CENSUS=1),owners=o)
# RPS selection excludes instrumented runs. Three balanced 5s pairs.
pairs={}
for mode in valid:
    if mode=='full':continue
    pp=[]
    for rep in range(3):
        pair={}
        for arm in (('full',mode) if rep%2==0 else (mode,'full')):
            label=f'screen-{mode}-{rep}-{arm}'
            if http(label,dict(TENSEI_MAP_COPY=arm),order=rep%2):
                pair[arm]=json.loads((out/label/'samples.json').read_text())
        pp.append(pair)
    pairs[mode]=pp
report={}
for mode,pp in pairs.items():
    report[mode]={}
    for c in (1,64):
        r=[];cpu=[]
        for pair in pp:
            if set(pair)!={'full',mode}:continue
            a=next(x for x in pair[mode] if x['concurrency']==c)
            b=next(x for x in pair['full'] if x['concurrency']==c)
            r.append(a['rps']/b['rps']);cpu.append(a['cpu_us_per_response']/b['cpu_us_per_response'])
        report[mode][str(c)]=dict(n=len(r),ratios=r,median=statistics.median(r) if r else None,cpu_median=statistics.median(cpu) if cpu else None)
(out/'map-pairs.json').write_text(json.dumps(pairs,indent=2))
(out/'map-summary.json').write_text(json.dumps(report,indent=2))
print('TENSEI_NEXT_SUMMARY',json.dumps(report),flush=True)
# Same gateway + PHP dispatcher, normal Symfony reset vs T. Neutral only.
# Not a product-equivalent or isolated Warm result; legacy remains separate.
for o in (1,4):
    for i in range(3):
        for arm in (('T','D0') if i%2==0 else ('D0','T')):
            http(f'common-neutral-{o}-{i}-{arm}',dict(TENSEI_NEUTRAL_CORPUS=1),owners=o,order=i%2,diag=arm=='D0')
# F0 patch never used for timed selection; restore vendor in finally.
with patched(app,out,php):
    for o in (1,4):
        for arm in ('D0','T'):
            http(f'f0-{o}-{arm}',dict(TENSEI_F0=1,TENSEI_DETAIL=1,TENSEI_NEUTRAL_CORPUS=1),owners=o,diag=arm=='D0')
if not all(status.values()):raise SystemExit('incomplete next tranche; inspect status')

# F1 bounded origin-form parser: preserve the original factory, query/form parsing,
# defaults, bags, listeners, and full fallback. Fixture-only vendor experiment.
f1_old="        if (($i = strcspn($uri, ':/?#')) && ':' === ($uri[$i] ?? null) && (strspn($uri, 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-.') !== $i || strcspn($uri, 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'))) {\n            throw new BadRequestException('Invalid URI: Scheme is malformed.');\n        }\n        if (false === $components = parse_url(\\strlen($uri) !== strcspn($uri, '?#') ? $uri : $uri.'#')) {\n            throw new BadRequestException('Invalid URI.');\n        }\n\n        $part = ($components['user'] ?? '').':'.($components['pass'] ?? '');\n\n        if (':' !== $part && \\strlen($part) !== strcspn($part, '[]')) {\n            throw new BadRequestException('Invalid URI: Userinfo is malformed.');\n        }\n        if (($part = $components['host'] ?? '') && !self::isHostValid($part)) {\n            throw new BadRequestException('Invalid URI: Host is malformed.');\n        }\n        if (isset($components['scheme']) && !isset($components['host']) && \\in_array(strtolower($components['scheme']), ['http', 'https'], true)) {\n            // Clients read \"http:example.com\" or \"http:/example.com\" as a URL on example.com, not as a path on the current host\n            throw new BadRequestException('Invalid URI: Host is missing.');\n        }\n        if (false !== ($i = strpos($uri, '\\\\')) && $i < strcspn($uri, '?#')) {\n            throw new BadRequestException('Invalid URI: A URI cannot contain a backslash.');\n        }\n        if (\\strlen($uri) !== strcspn($uri, \"\\r\\n\\t\")) {\n            throw new BadRequestException('Invalid URI: A URI cannot contain CR/LF/TAB characters.');\n        }\n        if ('' !== $uri && (\\ord($uri[0]) <= 32 || \\ord($uri[-1]) <= 32)) {\n            throw new BadRequestException('Invalid URI: A URI must not start nor end with ASCII control characters or spaces.');\n        }\n\n"
f1_new="        // F1 experimental: strict ASCII origin-form only. Everything else\n        // executes the exact original Symfony URI parser and validation.\n        if ('' !== $uri && '/' === $uri[0] && '/' !== ($uri[1] ?? '')\n            && \\strlen($uri) === strspn($uri, 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/-._~?=&%+[]')) {\n            $f1Query = strpos($uri, '?');\n            $components = false === $f1Query\n                ? ['path' => $uri]\n                : ['path' => substr($uri, 0, $f1Query), 'query' => substr($uri, $f1Query + 1)];\n        } else {\n            if (($i = strcspn($uri, ':/?#')) && ':' === ($uri[$i] ?? null) && (strspn($uri, 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-.') !== $i || strcspn($uri, 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'))) {\n                throw new BadRequestException('Invalid URI: Scheme is malformed.');\n            }\n            if (false === $components = parse_url(\\strlen($uri) !== strcspn($uri, '?#') ? $uri : $uri.'#')) {\n                throw new BadRequestException('Invalid URI.');\n            }\n\n            $part = ($components['user'] ?? '').':'.($components['pass'] ?? '');\n\n            if (':' !== $part && \\strlen($part) !== strcspn($part, '[]')) {\n                throw new BadRequestException('Invalid URI: Userinfo is malformed.');\n            }\n            if (($part = $components['host'] ?? '') && !self::isHostValid($part)) {\n                throw new BadRequestException('Invalid URI: Host is malformed.');\n            }\n            if (isset($components['scheme']) && !isset($components['host']) && \\in_array(strtolower($components['scheme']), ['http', 'https'], true)) {\n                // Clients read \"http:example.com\" or \"http:/example.com\" as a URL on example.com, not as a path on the current host\n                throw new BadRequestException('Invalid URI: Host is missing.');\n            }\n            if (false !== ($i = strpos($uri, '\\\\')) && $i < strcspn($uri, '?#')) {\n                throw new BadRequestException('Invalid URI: A URI cannot contain a backslash.');\n            }\n            if (\\strlen($uri) !== strcspn($uri, \"\\r\\n\\t\")) {\n                throw new BadRequestException('Invalid URI: A URI cannot contain CR/LF/TAB characters.');\n            }\n            if ('' !== $uri && (\\ord($uri[0]) <= 32 || \\ord($uri[-1]) <= 32)) {\n                throw new BadRequestException('Invalid URI: A URI must not start nor end with ASCII control characters or spaces.');\n            }\n\n        }\n\n"

f1_path=pathlib.Path(app)/'vendor/symfony/http-foundation/Request.php'
f1_original=f1_path.read_bytes()
f1_source=f1_original.decode()
if f1_source.count(f1_old)!=1:raise SystemExit('F1 exact source mismatch; no candidate applied')
f1_candidate=f1_source.replace(f1_old,f1_new).encode()
# Differential test against the untouched library, including a custom factory,
# unusual query strings, duplicates, malformed URIs, methods, cookies and form data.
f1_test=out/'f1-request-equivalence.php'
f1_test.write_text(r"""<?php
require $argv[1].'/vendor/autoload.php';
use Symfony\Component\HttpFoundation\Request;
class TenseiF1Request extends Request {}
$uris=['/','/probe?bench=1','/probe?','/probe??','/x?a=1&a=2','/x?a[]=1&a[]=2',
    '/x?x=a+b&y=%2F','/x?a=1&amp;b=2','/x?x=%00','/x/%FF','/x//y','//host/path',
    'https://example.com:8443/a?x=1','http:/example.com','/a#fragment','/a?x=#y',
    '/a?x=1;y=2','/a?x=@:!','/a\\b',"/a\r\nb","/a\tb","/a\0b",' /a','/a ',
    'foo:bar','http://user:pass@example.com/','/a?x=%','/a?x=%ZZ','/./../a',
    '/a?x=1?y=2','/a?=x&&y=','/a?x.y=1','/a?x%5By%5D=z',''];
mt_srand(140871);
$alphabet='abcdefghijklmnopqrstuvwxyz0123456789/-._~?=&%+[]:;#@! ';
for($i=0;$i<1024;$i++){
    $u='/';
    for($j=0,$n=mt_rand(0,48);$j<$n;$j++)$u.=$alphabet[mt_rand(0,strlen($alphabet)-1)];
    $uris[]=$u;
}
$methods=['GET','HEAD','POST','PUT','DELETE','PATCH','QUERY','OPTIONS','get'];
$rows=[];$factoryCalls=0;
foreach([false,true] as $custom){
    Request::setFactory($custom?function(...$args)use(&$factoryCalls){++$factoryCalls;return new TenseiF1Request(...$args);}:null);
    foreach($uris as $i=>$uri){
        $method=$methods[$i%count($methods)];
        $form=$i%3===0?['x'=>['1','2'],'dup'=>'form']:[];
        $cookies=['a'=>'b','encoded'=>'a+b'];
        $server=['REQUEST_TIME'=>123456789,'REQUEST_TIME_FLOAT'=>123456789.25,
            'HTTP_HOST'=>'localhost','HTTP_X_TEST'=>['a','b'],'CONTENT_TYPE'=>'application/x-www-form-urlencoded'];
        try{
            $r=Request::create($uri,$method,$form,$cookies,[],$server,'x=body');
            $rows[]=[get_class($r),$r->query->all(),$r->request->all(),$r->attributes->all(),
                $r->cookies->all(),$r->files->all(),$r->server->all(),$r->headers->all(),
                $r->getContent(),$r->getMethod(),$r->getRequestUri(),$r->getPathInfo(),$r->getUri()];
        }catch(Throwable $e){$rows[]=[get_class($e),$e->getMessage()];}
    }
}
Request::setFactory(null);
echo serialize([$rows,$factoryCalls]);
""")
import hashlib
def f1_differential():
    return subprocess.run([php,'-n',str(f1_test.resolve()),str(pathlib.Path(app).resolve())],
        check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90).stdout
def f1_write(candidate):
    f1_path.write_bytes(f1_candidate if candidate else f1_original)
try:
    f1_write(False)
    expected=f1_differential()
    f1_write(True)
    subprocess.run([php,'-n','-l',str(f1_path)],check=True)
    actual=f1_differential()
    if not expected or actual!=expected:raise SystemExit('F1 Request differential failed; no timing')
    (out/'f1-equivalence.json').write_text(json.dumps(dict(
        original=hashlib.sha256(f1_original).hexdigest(),
        candidate=hashlib.sha256(f1_candidate).hexdigest(),
        differential=hashlib.sha256(actual).hexdigest()),indent=2))
    print('TENSEI_F1_DIFFERENTIAL_OK',flush=True)
    for k in (1,8,32,64,128):
        for o in (1,4):
            if not http(f'f1-gate-k{k}-{o}',dict(TENSEI_TRACKED_EPOCH=k),True,o):
                raise SystemExit('F1 isolation gate failed; no timing')
    f1_pairs=[]
    for rep in range(6):
        pair={}
        for arm in (('control','f1') if rep%2==0 else ('f1','control')):
            f1_write(arm=='f1')
            label=f'f1-pair-{rep}-{arm}'
            if not http(label,order=rep%2,seconds=10):
                raise SystemExit('F1 benchmark failed')
            pair[arm]=json.loads((out/label/'samples.json').read_text())
        f1_pairs.append(pair)
    f1_summary={}
    for c in (1,64):
        rows=[]
        for pair in f1_pairs:
            a=next(x for x in pair['f1'] if x['concurrency']==c)
            b=next(x for x in pair['control'] if x['concurrency']==c)
            rows.append(dict(rps=a['rps']/b['rps'],cpu=a['cpu_us_per_response']/b['cpu_us_per_response'],
                p99=a['p99_ms']/b['p99_ms']))
        f1_summary[str(c)]={key:statistics.median(row[key] for row in rows) for key in ('rps','cpu','p99')}
        f1_summary[str(c)]['pairs']=rows
    (out/'f1-summary.json').write_text(json.dumps(f1_summary,indent=2))
    print('TENSEI_F1_SUMMARY',json.dumps(f1_summary),flush=True)
finally:
    f1_write(False)


# F2: no route/argument caching, no bypass of matching or resolver chain.
root=pathlib.Path(app)/'vendor/symfony/http-kernel'
f2_edits={
    root/'Controller/ArgumentResolver.php':(
        r'if (isset($disabledResolvers[\is_int($name)',
        r'if ($disabledResolvers && isset($disabledResolvers[\is_int($name)'),
    root/'EventListener/RouterListener.php':(
        'if ($query = array_filter($query, static fn ($value) => null !== $value)) {',
        'if ($query && ($query = array_filter($query, static fn ($value) => null !== $value))) {'),
}
f2_original={p:p.read_bytes() for p in f2_edits}
f2_candidate={}
for p,(old,new) in f2_edits.items():
    s=f2_original[p].decode()
    if s.count(old)!=1:raise SystemExit('F2 exact source mismatch: '+str(p))
    f2_candidate[p]=s.replace(old,new).encode()
def f2_write(enabled):
    for p,data in (f2_candidate if enabled else f2_original).items():p.write_bytes(data)
try:
    f1_write(True)
    f2_write(True)
    for p in f2_edits:subprocess.run([php,'-n','-l',str(p)],check=True)
    for k in (1,8,32,64,128):
        for o in (1,4):
            if not http(f'f2-gate-k{k}-{o}',dict(TENSEI_MAP_COPY='block256',TENSEI_TRACKED_EPOCH=k),True,o):
                raise SystemExit('F2 gate failed')
    pairs=[]
    for rep in range(8):
        pair={}
        for arm in (('control','f2') if rep%2==0 else ('f2','control')):
            f2_write(arm=='f2')
            label=f'f2-pair-{rep}-{arm}'
            if not http(label,dict(TENSEI_MAP_COPY='block256'),order=rep%2,seconds=10):
                raise SystemExit('F2 benchmark failed')
            pair[arm]=json.loads((out/label/'samples.json').read_text())
        pairs.append(pair)
    summary={}
    for c in (1,64):
        rows=[]
        for pair in pairs:
            a=next(x for x in pair['f2'] if x['concurrency']==c)
            b=next(x for x in pair['control'] if x['concurrency']==c)
            rows.append(dict(rps=a['rps']/b['rps'],cpu=a['cpu_us_per_response']/b['cpu_us_per_response'],p99=a['p99_ms']/b['p99_ms'],absolute_rps=a['rps']))
        summary[str(c)]={key:statistics.median(row[key] for row in rows) for key in rows[0]}
        summary[str(c)]['pairs']=rows
    (out/'f2-raw.json').write_text(json.dumps(pairs,indent=2))
    (out/'f2-summary.json').write_text(json.dumps(summary,indent=2))
    print('TENSEI_F2_SUMMARY',json.dumps(summary),flush=True)
finally:
    f2_write(False)
    f1_write(False)
