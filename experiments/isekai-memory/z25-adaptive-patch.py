#!/usr/bin/env python3
"""Experimental adaptive epoch: only change when the existing verified rearm executes."""
import pathlib,sys
p=pathlib.Path(sys.argv[1])
s=p.read_text()
def replace(old,new):
    global s
    assert s.count(old)==1,old
    s=s.replace(old,new)
replace('    unsigned epoch_pos;', '    unsigned epoch_pos;\n    uint64_t epoch_first_union;')
replace('static _Thread_local bool epoch_detail, epoch_word_ranges;', 'static _Thread_local bool epoch_detail, epoch_word_ranges, epoch_adaptive;\nstatic _Thread_local uint64_t epoch_early_rearms;')
replace('    epoch_detail=getenv("TENSEI_DETAIL")', '    epoch_adaptive=getenv("TENSEI_Z25_ADAPTIVE")&&!strcmp(getenv("TENSEI_Z25_ADAPTIVE"),"1");\n    epoch_detail=getenv("TENSEI_DETAIL")')
replace('    if(++a->epoch_pos==epoch_k){', '''    // Copy/discard above is unchanged. Early rearm is allowed only at the
    // same quiescent boundary as the existing fixed-K path.
    if(!a->epoch_pos)a->epoch_first_union=total;
    ++a->epoch_pos;
    uint64_t margin=a->epoch_first_union/4;
    if(margin<16)margin=16;
    bool early=epoch_adaptive&&a->epoch_pos>=8&&a->epoch_pos<epoch_k&&
        total>a->epoch_first_union&&total-a->epoch_first_union>=margin;
    if(a->epoch_pos==epoch_k||early){
        if(early)++epoch_early_rearms;''')
p.write_text(s)
p=p.with_name('http.c')
s=p.read_text()
replace('    if(epoch_k)fprintf(stderr,"TENSEI_EPOCH_PROFILE', '    if(epoch_k)fprintf(stderr,"TENSEI_Z25_ADAPTIVE enabled=%d early_rearms=%llu\\n",(int)epoch_adaptive,(unsigned long long)epoch_early_rearms);\n    if(epoch_k)fprintf(stderr,"TENSEI_EPOCH_PROFILE')
p.write_text(s)
