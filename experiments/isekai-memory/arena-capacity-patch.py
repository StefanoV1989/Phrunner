#!/usr/bin/env python3
"""Generic larger laboratory arena variant; no framework knowledge.
Apply after shared PGO training, to the disposable source worktree only.
"""
import pathlib,sys
p=pathlib.Path(sys.argv[1])
s=p.read_text()
old='#define CAPACITY (64ul*1024*1024)'
assert s.count(old)==1
s=s.replace(old,'''#ifndef TENSEI_ARENA_MIB
#define TENSEI_ARENA_MIB 64ul
#endif
_Static_assert(TENSEI_ARENA_MIB>=64 && TENSEI_ARENA_MIB<=512,"bounded experimental arena");
#define CAPACITY (TENSEI_ARENA_MIB*1024ul*1024ul)''')
old='    if(start>CAPACITY||size>CAPACITY-start)return NULL;'
assert s.count(old)==1
s=s.replace(old,'''    if(start>CAPACITY||size>CAPACITY-start){
        fprintf(stderr,"TENSEI_ARENA_EXHAUSTED capacity=%zu used=%zu requested=%zu alignment=%zu\\n",(size_t)CAPACITY,a->used,size,alignment);
        return NULL;
    }''')
old='    eval_ok(bootstrap,"bootstrap");'
assert s.count(old)==1
s=s.replace(old,'''    fprintf(stderr,"TENSEI_ARENA_BOOT capacity=%zu used=%zu\\n",(size_t)CAPACITY,a->used);
    eval_ok(bootstrap,"bootstrap");
    fprintf(stderr,"TENSEI_ARENA_BOOT_DONE capacity=%zu used=%zu peak=%zu\\n",(size_t)CAPACITY,a->used,a->peak);''')
p.write_text(s)
