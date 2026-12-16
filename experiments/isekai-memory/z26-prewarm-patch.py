#!/usr/bin/env python3
"""Bounded Zend small-bin prewarm before sealing. No allocator hot-path patch."""
import pathlib,sys
p=pathlib.Path(sys.argv[1])
s=p.read_text()
old='    ZVAL_STRING(&a->callable,function);\n    seal(a,id);'
assert s.count(old)==1
new='''    ZVAL_STRING(&a->callable,function);
    const char *small_prewarm=getenv("TENSEI_Z26_PREWARM");
    if(small_prewarm&&!strcmp(small_prewarm,"1")){
        // Use only ordinary Zend allocation/free on the selected heap.
        // Keep the entire batch live to exercise free-list refill; then
        // free every allocation before seal. Never retain a request pointer.
        const size_t sizes[]={32,64,128,256,512};
        void *slots[5][64];
        size_t before=zend_memory_usage(0);
        size_t used_before=a->used;
        for(size_t b=0;b<5;b++)for(size_t i=0;i<64;i++){
            slots[b][i]=emalloc(sizes[b]);
            CHECK(slots[b][i],"small prewarm allocation");
            memset(slots[b][i],0,sizes[b]);
        }
        for(size_t b=5;b>0;b--)for(size_t i=64;i>0;i--)
            efree(slots[b-1][i-1]);
        CHECK(zend_memory_usage(0)==before,"small prewarm live-byte accounting");
        CHECK(zend_mm_get_heap()==a->heap,"small prewarm heap identity");
        fprintf(stderr,"TENSEI_Z26_PREWARM enabled=1 live_bytes=%zu arena_before=%zu arena_after=%zu\\n",before,used_before,a->used);
    }else{
        fprintf(stderr,"TENSEI_Z26_PREWARM enabled=0 live_bytes=%zu arena_before=%zu arena_after=%zu\\n",zend_memory_usage(0),a->used,a->used);
    }
    seal(a,id);'''
s=s.replace(old,new)
p.write_text(s)
