#!/usr/bin/env python3
"""Experimental install-time recommendation only; no runtime/config changes."""
import json, math, os, pathlib, argparse
def read(path):
    try:return pathlib.Path(path).read_text().strip()
    except OSError:return None
def limits():
    logical=len(os.sched_getaffinity(0))
    ram=None
    for line in (read('/proc/meminfo') or '').splitlines():
        if line.startswith('MemTotal:'):ram=int(line.split()[1])*1024;break
    # cgroup v2, including ancestors; v1/unavailable quota explicitly unknown.
    rel=next((x.split(':',2)[2] for x in (read('/proc/self/cgroup') or '').splitlines() if x.startswith('0::')),None)
    quota=None;memory=None
    root=pathlib.Path('/sys/fs/cgroup')
    if rel is not None:
        leaf=root/rel.lstrip('/')
        if not leaf.is_dir():leaf=root
        for p in [leaf,*leaf.parents]:
            if p!=root and root not in p.parents:break
            v=read(p/'cpu.max')
            if v:
                q,t=v.split()
                if q!='max':quota=min(quota if quota is not None else math.inf,int(q)/int(t))
            v=read(p/'memory.max')
            if v and v!='max':memory=min(memory if memory is not None else math.inf,int(v))
    effective=min(logical,quota) if quota is not None else logical
    available=min(ram,memory) if ram is not None and memory is not None else (memory if memory is not None else ram)
    return dict(affinity_logical_cpus=logical,cpu_quota=quota,effective_cpus=effective,host_ram_bytes=ram,cgroup_memory_bytes=memory,memory_budget_bytes=available,cgroup_v2_detected=rel is not None)
def recommend(cpus,ram):
    # Conservative provisional limits only; full PHP app size unknown.
    threads=max(1,min(4,math.floor(cpus)))
    mib=ram/1048576 if ram is not None else 0
    if mib<1024:threads=min(threads,2);total=8
    elif mib<2048:total=16
    else:total=32
    # Grouping has no established benefit yet. Keep one group as default
    # until equal-total benchmarks justify the additional grouping.
    return dict(php_threads=threads,experimental_worlds_per_thread=1,experimental_fibers_per_world=total,experimental_max_fibers_per_thread=total,mode='fixed',status='provisional; experimental settings not accepted by production Saker config')
def selftest():
    assert recommend(4,4*1024**3)['php_threads']==4
    assert recommend(2,1024**3)['php_threads']==2
    assert recommend(.5,512*1024**2)['php_threads']==1
    assert recommend(32,512*1024**2)['php_threads']==2
    assert recommend(4,None)['experimental_max_fibers_per_thread']==8
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if a.self_test:selftest()
    l=limits();print(json.dumps(dict(hardware=l,recommendation=recommend(l['effective_cpus'],l['memory_budget_bytes'])),indent=2))
