#!/usr/bin/env python3
"""CI-only WordPress experiment: isolate malloc-backed realpath cache per request."""
from pathlib import Path
import sys

probe, http = map(Path, sys.argv[1:])
def replace_once(s, old, new):
    assert s.count(old)==1, old
    return s.replace(old,new)

s=probe.read_text()
s=replace_once(s,'#include "zend_map_ptr.h"','#include "zend_map_ptr.h"\n#include "zend_virtual_cwd.h"')
s=replace_once(s,'static _Thread_local arena worlds[4];','''static _Thread_local arena worlds[4];
static _Thread_local bool wp_request_realpath;
static void wp_realpath_empty(void){
    CHECK(realpath_cache_size()==0,"WordPress realpath bytes retained");
    realpath_cache_bucket **b=realpath_cache_get_buckets();
    for(zend_long i=0;i<realpath_cache_max_buckets();++i)
        CHECK(b[i]==NULL,"WordPress realpath bucket retained");
}
''')
s=replace_once(s,'    seal(a,id);','''    // The cache is malloc-backed, not protected by the arena snapshot.
    // Never capture a pointer to an external cache entry.
    if(wp_request_realpath){realpath_cache_clean();wp_realpath_empty();}
    seal(a,id);''')
probe.write_text(s)

s=http.read_text()
s=replace_once(s,'static _Thread_local uint64_t http_requests,http_dispatch,http_reset;','''static _Thread_local uint64_t http_requests,http_dispatch,http_reset;
static _Thread_local bool wp_sample_trace;
static _Thread_local uint64_t wp_cache_cleaned,wp_cache_nonempty,wp_cache_peak;''')
s=replace_once(s,'    if(verified_fixture_required)\n        CHECK(tracked_verify&&epoch_k,"verified fixture requires tracked-verified epoch");','''    if(verified_fixture_required)
        CHECK(tracked_verify&&epoch_k,"verified fixture requires tracked-verified epoch");
    const char *wp_cache=getenv("TENSEI_CI_WP_REALPATH");
    const char *wp_trace=getenv("TENSEI_CI_WP_SAMPLE_TRACE");
    bool wp_bench=getenv("TENSEI_CI_WP_BENCH_MULTI")&&!strcmp(getenv("TENSEI_CI_WP_BENCH_MULTI"),"1");
    CHECK((!wp_cache&&!wp_trace)||(verified_fixture_required&&tracked_verify&&wp_bench),"WordPress cache/trace experiment must be verified timing only");
    CHECK(!wp_cache||!strcmp(wp_cache,"1"),"invalid WordPress cache experiment");
    CHECK(!wp_trace||!strcmp(wp_trace,"1"),"invalid WordPress trace experiment");
    wp_request_realpath=wp_cache!=NULL;
    wp_sample_trace=wp_trace!=NULL;''')
s=replace_once(s,'    bool trace=http_requests<4||(uri.len>=11&&!memcmp(uri.ptr,"/__sandbox/",11));','''    if(wp_request_realpath)wp_realpath_empty();
    // Errors, counters and full restore verification remain unconditional.
    bool trace=http_requests<4||(wp_sample_trace?(http_requests%1024==0):(uri.len>=11&&!memcmp(uri.ptr,"/__sandbox/",11)));''')
s=replace_once(s,'    restore_sample=sample;\n    if(disposable){','''    restore_sample=sample;
    if(wp_request_realpath){
        zend_long used=realpath_cache_size();
        CHECK(used>=0,"WordPress realpath size");
        if(used>0)++wp_cache_nonempty;
        if((uint64_t)used>wp_cache_peak)wp_cache_peak=(uint64_t)used;
        realpath_cache_clean();
        wp_realpath_empty();
        ++wp_cache_cleaned;
    }
    if(disposable){''')
s=replace_once(s,'    restore_sample=false;\n    uint64_t reset_elapsed','''    if(wp_request_realpath)wp_realpath_empty();
    restore_sample=false;
    uint64_t reset_elapsed''')
s=replace_once(s,'void tensei_owner_end(void){','''void tensei_owner_end(void){
    if(wp_request_realpath){
        CHECK(wp_cache_cleaned==http_requests,"WordPress realpath cleanup coverage");
        fprintf(stderr,"TENSEI_WP_REALPATH_CLEANED owner=%u requests=%llu nonempty=%llu peak=%llu\\n",owner_rank,(unsigned long long)wp_cache_cleaned,(unsigned long long)wp_cache_nonempty,(unsigned long long)wp_cache_peak);
    }''')
http.write_text(s)
