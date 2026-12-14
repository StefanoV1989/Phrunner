#!/usr/bin/env python3
"""Experimental static recommendation policy; does not write Saker config."""
import argparse, json, math, os, pathlib
MIB=1024**2
# These are planning estimates, NOT measured native Zend World allocations.
WORKER_ESTIMATE=128*MIB
CONTEXT_ESTIMATE=4*MIB
VALIDATED_WORKER_CEILING=4 # fixture only; native World release gate outstanding
TARGET_WORKER_CEILING=8
FIBER_CEILING=32 # conservative default; 64 is a candidate, not a default
def read(p):
    try:return pathlib.Path(p).read_text().strip()
    except OSError:return None
def inventory():
    affinity=len(os.sched_getaffinity(0))
    mem={}
    for line in (read('/proc/meminfo') or '').splitlines():
        if line.startswith(('MemTotal:','MemAvailable:')):
            k,v=line.split(':',1);mem[k]=int(v.split()[0])*1024
    rel=next((x.split(':',2)[2] for x in (read('/proc/self/cgroup') or '').splitlines() if x.startswith('0::')),None)
    quota=None;mem_limit=None;headroom=None
    root=pathlib.Path('/sys/fs/cgroup')
    if rel is not None:
        leaf=root/rel.lstrip('/')
        if not leaf.is_dir():leaf=root
        for p in [leaf,*leaf.parents]:
            if p!=root and root not in p.parents:break
            v=read(p/'cpu.max')
            if v:
                q,t=v.split()
                if q!='max':
                    limit=int(q)/int(t);quota=limit if quota is None else min(quota,limit)
            v=read(p/'memory.max')
            if v and v!='max':
                limit=int(v);mem_limit=limit if mem_limit is None else min(mem_limit,limit)
                current=read(p/'memory.current')
                if current is not None:
                    free=max(0,limit-int(current));headroom=free if headroom is None else min(headroom,free)
    def minimum(*values):
        vals=[v for v in values if v is not None]
        return min(vals) if vals else None
    return dict(affinity_logical_cpus=affinity,cpu_quota=quota,effective_cpus=minimum(affinity,quota),
        total_memory_bytes=minimum(mem.get('MemTotal'),mem_limit),
        available_memory_bytes=minimum(mem.get('MemAvailable'),headroom),
        cgroup_v2_detected=rel is not None,cgroup_v2_memory_limit=mem_limit,
        cgroup_v2_memory_headroom=headroom)
def recommend(cpus,total,available,worker_ceiling=VALIDATED_WORKER_CEILING):
    if not math.isfinite(cpus) or cpus<=0:raise ValueError('invalid CPU capacity')
    if worker_ceiling<1 or worker_ceiling>TARGET_WORKER_CEILING:raise ValueError('invalid ceiling')
    if any(v is not None and v<0 for v in (total,available)):raise ValueError('invalid memory')
    logical=max(1,math.floor(cpus))
    # Small hosts may use all logical worker slots, not reserved CPU cores.
    # Larger hosts leave at least 25% of logical slots for other services.
    target=min(TARGET_WORKER_CEILING,logical if logical<=4 else max(1,math.floor(logical*.75)))
    threads=min(target,worker_ceiling)
    # Reserve >=60% of total RAM and >=50% of currently available RAM.
    # Additionally reserve 512 MiB where possible. Budget is advisory, not RSS enforcement.
    known=total is not None and available is not None
    budget=max(0,min(int(total*.40),int(available*.50),total-512*MIB)) if known else 0
    # Choose conservative context width before reducing worker count.
    selected=None
    for w in range(threads,0,-1):
        for f in (FIBER_CEILING,16,8):
            estimate=w*(WORKER_ESTIMATE+f*CONTEXT_ESTIMATE)
            if estimate<=budget:
                selected=(w,f,estimate);break
        if selected:break
    result=dict(mode='fixed',runtime_adaptation=False,hardware_worker_target=target,
        fixture_worker_ceiling=worker_ceiling,experimental_fiber_ceiling_per_thread=FIBER_CEILING,
        advisory_memory_budget_bytes=budget,memory_measurements_known=known,
        worker_estimate_bytes=WORKER_ESTIMATE,context_estimate_bytes=CONTEXT_ESTIMATE,
        resource_budget_enforced=False,production_worlds_enabled=False,
        status='experimental recommendation only; native World memory and isolation not validated')
    if selected:
        w,f,estimate=selected
        result.update(php_threads_candidate=w,worlds_per_thread_candidate=1,fibers_per_world_candidate=f,
            max_fibers_per_thread_candidate=f,total_contexts_candidate=w*f,
            planning_estimate_bytes=estimate,classic_fallback_recommended=False)
    else:
        # Insufficient/unknown memory: don't recommend speculative World capacity.
        result.update(php_threads_candidate=1,worlds_per_thread_candidate=0,fibers_per_world_candidate=0,
            max_fibers_per_thread_candidate=0,total_contexts_candidate=0,
            planning_estimate_bytes=None,classic_fallback_recommended=True)
    return result
def test():
    GiB=1024*MIB
    for cpus,target in [(1,1),(2,2),(4,4),(6,4),(8,6),(12,8),(36,8)]:
        r=recommend(cpus,16*GiB,12*GiB)
        assert r['hardware_worker_target']==target and r['php_threads_candidate']==min(target,4)
        assert r['advisory_memory_budget_bytes']<=16*GiB*.4
        assert r['planning_estimate_bytes']<=r['advisory_memory_budget_bytes']
    assert recommend(4,4*GiB,3*GiB)['php_threads_candidate']==4
    assert recommend(36,64*GiB,48*GiB,8)['php_threads_candidate']==8
    assert recommend(4,16*GiB,128*MIB)['classic_fallback_recommended']
    assert recommend(4,512*MIB,400*MIB)['classic_fallback_recommended']
    assert recommend(4,None,None)['classic_fallback_recommended']
    assert recommend(.5,4*GiB,3*GiB)['php_threads_candidate']==1
    for n in (1,2,4,8,36):
        for total in (512*MIB,1*GiB,2*GiB,4*GiB,16*GiB,64*GiB):
            for free in (0,total//4,total//2,total):
                r=recommend(n,total,free)
                assert 1<=r['php_threads_candidate']<=min(max(1,n),4)
                assert r['max_fibers_per_thread_candidate']<=32
                assert r['advisory_memory_budget_bytes']<=min(total*.4,free*.5)
                if r['planning_estimate_bytes'] is not None:assert r['planning_estimate_bytes']<=r['advisory_memory_budget_bytes']
                assert not r['runtime_adaptation'] and not r['production_worlds_enabled']
    print('SAKER_STATIC_HEADROOM_POLICY_OK')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if a.self_test:test()
    h=inventory();print(json.dumps(dict(hardware=h,recommendation=recommend(h['effective_cpus'],h['total_memory_bytes'],h['available_memory_bytes'])),indent=2))
