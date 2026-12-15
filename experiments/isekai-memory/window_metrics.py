"""Strict drain telemetry parser. Never accept missing or corrupted records."""
import re
NATIVE=('thread','window','requests','dispatch_ns','reset_ns','samples','sampled_cpu_ns','sampled_minflt','sampled_majflt')
RUST=('owner','thread','window','requests','ingress_ns','queue_ns','native_call_ns','response_ns','canceled')
def _records(text,tag,keys):
    pattern=re.compile(re.escape(tag)+' '+ ' '.join(k+r'=([0-9]+)' for k in keys))
    result=[]
    for line in text.splitlines():
        if tag not in line:continue
        m=pattern.fullmatch(line)
        if m is None:raise ValueError('corrupt '+tag+': '+line[:500])
        result.append(dict(zip(keys,map(int,m.groups()))))
    if not result:raise ValueError('missing '+tag)
    return result
def parse_windows(text,owners):
    native=_records(text,'TENSEI_NATIVE_WINDOW',NATIVE)
    rust=_records(text,'TENSEI_RUST_WINDOW',RUST)
    def index(rows):
        result={}
        for row in rows:
            key=(row['thread'],row['window'])
            if key in result or not 0<=row['window']<64 or row['requests']<=0:
                raise ValueError('duplicate or invalid window: '+repr(row))
            result[key]=row
        return result
    n,r=index(native),index(rust)
    if n.keys()!=r.keys() or any(n[k]['requests']!=r[k]['requests'] for k in n):
        raise ValueError('native/Rust window coverage mismatch')
    owner_threads={(x['owner'],x['thread']) for x in rust}
    if len(owner_threads)!=owners or {o for o,t in owner_threads}!=set(range(owners)) or len({t for o,t in owner_threads})!=owners:
        raise ValueError('owner/thread coverage mismatch')
    drained=[int(x) for x in re.findall(r'^TENSEI_HTTP_OWNER_DRAINED requests=([0-9]+) ',text,re.M)]
    totals=[sum(x['requests'] for x in native if x['thread']==t) for o,t in owner_threads]
    if sorted(drained)!=sorted(totals):
        raise ValueError('drain/window request counts mismatch')
    return dict(native=native,rust=rust)
if __name__=='__main__':
    def record(tag,keys,values):
        return tag+' '+' '.join(f'{k}={v}' for k,v in zip(keys,values))
    lines=[]
    for owner in range(4):
        thread=100+owner
        lines.append(record('TENSEI_RUST_WINDOW',RUST,(owner,thread,0,10,20,30,40,50,0)))
        lines.append(record('TENSEI_NATIVE_WINDOW',NATIVE,(thread,0,10,20,30,1,5,0,0)))
        lines.append('TENSEI_HTTP_OWNER_DRAINED requests=10 dispatch_mean_us=1.0 reset_mean_us=1.0')
    good='\n'.join(lines)
    assert len(parse_windows(good,4)['native'])==4
    for bad in (good.replace('canceled=0','canceled=0TENSEI_HTTP_PROFILE',1),
                good.replace('requests=10','requests=11',1),
                '\n'.join(lines[1:]),good+'\n'+lines[0]):
        try:parse_windows(bad,4)
        except ValueError:pass
        else:raise AssertionError('accepted corrupt or incomplete telemetry')
    print('TENSEI_WINDOW_PARSER_SELFTEST_OK')
