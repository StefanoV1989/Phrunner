/* CI-only experiment: fixed-address private Zend chunk arena plus TSRM
 * resource image. No fork, no HTTP, no framework, no extension safety claim. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <time.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <linux/userfaultfd.h>
#include <linux/fs.h>
#ifndef UFFD_FEATURE_WP_ASYNC
#define UFFD_FEATURE_WP_ASYNC (1ULL<<15)
#endif
#ifndef UFFD_FEATURE_WP_UNPOPULATED
#define UFFD_FEATURE_WP_UNPOPULATED (1ULL<<13)
#endif
#ifndef UFFD_USER_MODE_ONLY
#define UFFD_USER_MODE_ONLY 1
#endif
#ifndef PAGEMAP_SCAN
struct page_region {uint64_t start,end,categories;};
struct pm_scan_arg {
    uint64_t size,flags,start,end,walk_end,vec,vec_len,max_pages;
    uint64_t category_inverted,category_mask,category_anyof_mask,return_mask;
};
#define PAGEMAP_SCAN _IOWR('f',16,struct pm_scan_arg)
#define PAGE_IS_WRITTEN (1U<<1)
#define PM_SCAN_CHECK_WPASYNC (1U<<1)
#endif
#include "php.h"
#include "SAPI.h"
#include "sapi/embed/php_embed.h"
#include "zend_alloc.h"
#include "zend_exceptions.h"
#include "zend_ini.h"
#include "zend_map_ptr.h"
#include "TSRM.h"
extern int saker_tsrm_probe_create(int);
extern int saker_tsrm_probe_select(int);
extern int saker_tsrm_probe_destroy(int);
extern void isekai_mm_arm(const zend_mm_handlers*,void*,size_t);
extern void *isekai_tsrm_capture(int);
extern size_t isekai_tsrm_image_size(void*);
extern int isekai_tsrm_restore(int,void*);
extern void *isekai_gc_capture(void);
extern int isekai_gc_restore(void*);
extern int tensei_pcre_quiesce(HashTable*);
extern void tensei_pcre_restore_cache(const HashTable*);
#define CHECK(x,label) do{if(!(x)){fprintf(stderr,"ISEKAI_MEMORY_FAIL %s line=%d errno=%d\n",label,__LINE__,errno);fflush(stderr);_Exit(1);}}while(0)
#define ALIGN (2ul*1024*1024)
#define CAPACITY (64ul*1024*1024)
typedef struct {
    HashTable *address;
    HashTable header;
    unsigned char *data;
    size_t length;
} table_image;
typedef struct {
    unsigned char *base;
    size_t used,baseline,peak;
    uint64_t alloc_calls,free_calls;
    int fd;
    const unsigned char *resident_image;
    int uffd,pagemap;
    struct page_region *dirty_regions;
    size_t dirty_capacity,tracked_len;
    void *tsrm_image;
    void *gc_image;
    void **map_image;
    size_t map_static_size,map_last;
    table_image native_tables[3];
    zend_ini_entry *precision_entry;
    zend_ini_entry precision_image;
    zend_mm_heap *heap;
    zval callable;
    int marker;
} arena;
static _Thread_local arena worlds[4];
static _Thread_local bool resident_reset,tracked_reset,tracked_verify;
static _Thread_local bool block_reset,bulk_reset,light_verify,restore_sample;
static _Thread_local uint64_t restore_samples,restore_native_ns,restore_memory_ns,restore_context_ns,light_checks;
static _Thread_local uint64_t resident_compared,resident_copied;
static _Thread_local uint64_t tracked_scans,tracked_pages,tracked_ranges,tracked_checks,tracked_scan_ns,tracked_copy_ns,tracked_arm_ns;
typedef struct {
    int id,width,rounds;
    uint64_t dispatch,reset,elapsed;
} owner_job;
static pthread_barrier_t ready,finished;
static atomic_int active,peak;
static void barrier(pthread_barrier_t *b){
    int rc=pthread_barrier_wait(b);
    CHECK(rc==0||rc==PTHREAD_BARRIER_SERIAL_THREAD,"owner barrier");
}
static uint64_t ns(void){
    struct timespec t;CHECK(clock_gettime(CLOCK_MONOTONIC,&t)==0,"clock");
    return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;
}
static void *chunk_alloc(zend_mm_storage *storage,size_t size,size_t alignment){
    arena *a=*(arena**)storage->data;
    if(!alignment||(alignment&(alignment-1))||alignment>ALIGN)return NULL;
    size_t start=(a->used+alignment-1)&~(alignment-1);
    if(start>CAPACITY||size>CAPACITY-start)return NULL;
    void *p=a->base+start;
    CHECK(((uintptr_t)p&(alignment-1))==0,"custom chunk alignment");
    a->used=start+size;
    if(a->used>a->peak)a->peak=a->used;
    ++a->alloc_calls;
    return p;
}
static void chunk_free(zend_mm_storage *storage,void *ptr,size_t size){
    arena *a=*(arena**)storage->data;
    uintptr_t p=(uintptr_t)ptr,b=(uintptr_t)a->base;
    CHECK(p>=b&&p-b<=CAPACITY&&size<=CAPACITY-(p-b),"foreign chunk free");
    ++a->free_calls;
    // Bump storage: Zend can reuse its own cached chunks, but physical
    // reclamation is deferred until whole-world discard.
}
static const zend_mm_handlers handlers={chunk_alloc,chunk_free,NULL,NULL};
static void reserve(arena *a){
    void *p=mmap(NULL,CAPACITY+ALIGN,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    CHECK(p!=MAP_FAILED,"reserve arena");
    uintptr_t raw=(uintptr_t)p,aligned=(raw+ALIGN-1)&~(ALIGN-1);
    size_t lead=aligned-raw,tail=ALIGN-lead;
    if(lead)CHECK(munmap(p,lead)==0,"unmap alignment lead");
    if(tail)CHECK(munmap((void*)(aligned+CAPACITY),tail)==0,"unmap alignment tail");
    a->base=(unsigned char*)aligned;a->fd=a->uffd=a->pagemap=-1;
}
static void eval_ok(const char *code,const char *label){
    volatile int ok=0;
    zend_first_try{ok=zend_eval_string((char*)code,NULL,(char*)label)==SUCCESS&&!EG(exception);}
    zend_catch{ok=0;}zend_end_try();
    if(!ok&&EG(exception))fprintf(stderr,"ISEKAI_MEMORY_EXCEPTION class=%s\n",ZSTR_VAL(EG(exception)->ce->name));
    CHECK(ok,label);
}
static const char boot[]=
    "class SnapshotObject {public static int $counter=11;public int $value=17;public array $nested=['x'=>23];}"
    "function snapshot_counter(bool $mutate){static $n=7;if($mutate)++$n;return $n;}"
    "$GLOBALS['snapshot_obj']=new SnapshotObject();"
    "$GLOBALS['snapshot_alias']=&$GLOBALS['snapshot_obj'];"
    "$GLOBALS['snapshot_arr']=['x'=>31,'nested'=>['a','b']];"
    "$GLOBALS['snapshot_ref']=&$GLOBALS['snapshot_arr']['x'];"
    "$GLOBALS['snapshot_id']=spl_object_id($GLOBALS['snapshot_obj']);"
    "$GLOBALS['snapshot_gc']=new stdClass();$GLOBALS['snapshot_gc']->self=$GLOBALS['snapshot_gc'];"
    "$GLOBALS['snapshot_gc']->value=71;"
    "$_GET=['neutral'=>true]; snapshot_counter(false);"
    "function snapshot_request(int $token,bool $large):int{"
    "if($GLOBALS['snapshot_obj']->value!==17||$GLOBALS['snapshot_obj']->nested!==['x'=>23]"
    "||$GLOBALS['snapshot_alias']!==$GLOBALS['snapshot_obj']||SnapshotObject::$counter!==11"
    "||snapshot_counter(false)!==7||$GLOBALS['snapshot_arr']!==['x'=>31,'nested'=>['a','b']]"
    "||$GLOBALS['snapshot_ref']!==31||$_GET!==['neutral'=>true]"
    "||spl_object_id($GLOBALS['snapshot_obj'])!==$GLOBALS['snapshot_id']"
    "||isset($GLOBALS['snapshot_transient']))throw new Exception('dirty heap snapshot');"
    "if($GLOBALS['snapshot_gc']->self!==$GLOBALS['snapshot_gc']||$GLOBALS['snapshot_gc']->value!==71)"
    "throw new Exception('dirty cyclic object');"
    "if(ini_get('precision')!=='14')throw new Exception('dirty persistent INI precision');"
    "if(class_exists('TenseiTransient',false)||function_exists('tensei_transient')||defined('TENSEI_TRANSIENT'))throw new Exception('dirty symbol registry');"
    "eval('class TenseiTransient {} function tensei_transient(){return 17;}');"
    "define('TENSEI_TRANSIENT',$token);if(tensei_transient()!==17||TENSEI_TRANSIENT!==$token)throw new Exception('symbol mutation');"
    "if(preg_match('/^(?<tensei_value>[0-9]+)$/',(string)$token,$match)!==1||$match['tensei_value']!==(string)$token)throw new Exception('named PCRE capture');"
    "if(preg_match('/^(?<tensei_other>v[0-9]+)$/','v'.$token,$other)!==1||$other['tensei_other']!=='v'.$token)throw new Exception('second PCRE capture');"
    "if($large&&preg_match('/^'.($token%127).'(?<dynamic>[0-9]+)$/',($token%127).'42',$dynamic)!==1)throw new Exception('dynamic PCRE pattern');"
    "$GLOBALS['snapshot_gc']->value=$token;"
    "$GLOBALS['snapshot_alias']->value=$token;"
    "$GLOBALS['snapshot_obj']->nested['x']=$token;SnapshotObject::$counter=$token;"
    "$GLOBALS['snapshot_ref']=$token;$GLOBALS['snapshot_arr']['nested'][]=$token;"
    "$_GET=['token'=>$token];if(snapshot_counter(true)!==8)throw new Exception('static mutation');"
    "if(ini_set('precision','9')===false||ini_get('precision')!=='9')throw new Exception('INI mutation');"
    "$tmp=new stdClass();$tmp->self=$tmp;unset($tmp);if($large)gc_collect_cycles();"
    "$GLOBALS['snapshot_transient']=$large?str_repeat('x',3*1024*1024):array_fill(0,512,$token);"
    "if($GLOBALS['snapshot_obj']->value!==$token||$GLOBALS['snapshot_arr']['x']!==$token)"
    "throw new Exception('reference mutation');return $token;}";
/* The compiler's per-world class/function tables and executor constants
 * use persistent backing storage even when their entries point into the
 * request arena. A raw TSRM image restores only the table pointers.
 * Reserve bounded capacity before capture, then copy the live region.
 * Reject relocation/layout changes rather than copying into freed memory.
 * This fixture is not a general persistent-allocator snapshot. */
static void table_capture(table_image *im,HashTable *ht){
    CHECK(ht&&HT_IS_INITIALIZED(ht)&&!HT_IS_PACKED(ht),"native mixed table");
    CHECK(ht->nNumUsed<=UINT32_MAX-256,"native table reserve");
    zend_hash_extend(ht,ht->nNumUsed+256,0);
    CHECK(HT_IS_INITIALIZED(ht)&&!HT_IS_PACKED(ht),"native mixed table reserved");
    im->address=ht;im->header=*ht;
    im->length=HT_USED_SIZE(ht);
    im->data=malloc(im->length);CHECK(im->data,"native table image");
    memcpy(im->data,HT_GET_DATA_ADDR(ht),im->length);
}
static void table_restore(table_image *im,HashTable *ht){
    CHECK(ht==im->address&&ht->arData==im->header.arData&&
          ht->nTableSize==im->header.nTableSize&&ht->nTableMask==im->header.nTableMask&&
          HT_IS_INITIALIZED(ht)&&!HT_IS_PACKED(ht),"native table moved");
    memcpy(HT_GET_DATA_ADDR(ht),im->data,im->length);
    *ht=im->header;
}
/* Linux 6.7+ async UFFD-WP dirty tracking. Per-world disjoint ranges,
 * no global clear_refs and no userspace fault handler. ABI from Linux v6.11.
 * Unsupported kernels fail explicitly; no silent resident fallback. */
static void tracked_arm(arena *a){
    struct uffdio_writeprotect wp={.range={.start=(uintptr_t)a->base,.len=a->tracked_len},.mode=UFFDIO_WRITEPROTECT_MODE_WP};
    CHECK(ioctl(a->uffd,UFFDIO_WRITEPROTECT,&wp)==0,"tracked writeprotect");
}
static size_t tracked_scan(arena *a){
    struct pm_scan_arg scan={
        .size=sizeof(scan),.flags=PM_SCAN_CHECK_WPASYNC,
        .start=(uintptr_t)a->base,.end=(uintptr_t)a->base+a->tracked_len,
        .vec=(uintptr_t)a->dirty_regions,.vec_len=a->dirty_capacity,
        .category_mask=PAGE_IS_WRITTEN,.return_mask=PAGE_IS_WRITTEN
    };
    int n=ioctl(a->pagemap,PAGEMAP_SCAN,&scan);
    CHECK(n>=0&&(size_t)n<=a->dirty_capacity&&scan.walk_end==scan.end,"tracked complete pagemap scan");
    uintptr_t last=(uintptr_t)a->base;
    for(int i=0;i<n;i++){
        struct page_region *r=&a->dirty_regions[i];
        CHECK(r->start>=last&&r->end>r->start&&r->end<=scan.end&&
              !(r->start&4095)&&!(r->end&4095)&&(r->categories&PAGE_IS_WRITTEN),"tracked region bounds");
        last=r->end;
    }
    return (size_t)n;
}
static void tracked_setup(arena *a){
    CHECK(sysconf(_SC_PAGESIZE)==4096,"tracked 4K pages");
    a->tracked_len=(a->baseline+4095)&~(size_t)4095;
    CHECK(a->tracked_len<=CAPACITY,"tracked length");
    CHECK(madvise(a->base,a->tracked_len,MADV_NOHUGEPAGE)==0,"tracked no hugepage");
    for(size_t off=0;off<a->tracked_len;off+=4096){
        volatile unsigned char *p=a->base+off;unsigned char v=*p;*p=v;
    }
    a->uffd=(int)syscall(SYS_userfaultfd,O_CLOEXEC|O_NONBLOCK|UFFD_USER_MODE_ONLY);
    CHECK(a->uffd>=0,"tracked userfaultfd unavailable");
    struct uffdio_api api={.api=UFFD_API,.features=UFFD_FEATURE_WP_ASYNC|UFFD_FEATURE_WP_UNPOPULATED};
    CHECK(ioctl(a->uffd,UFFDIO_API,&api)==0&&
          (api.features&UFFD_FEATURE_WP_ASYNC)&&(api.features&UFFD_FEATURE_WP_UNPOPULATED),"tracked WP_ASYNC unavailable");
    struct uffdio_register reg={.range={.start=(uintptr_t)a->base,.len=a->tracked_len},.mode=UFFDIO_REGISTER_MODE_WP};
    CHECK(ioctl(a->uffd,UFFDIO_REGISTER,&reg)==0,"tracked register");
    a->pagemap=open("/proc/self/pagemap",O_RDONLY|O_CLOEXEC);
    CHECK(a->pagemap>=0,"tracked pagemap open");
    a->dirty_capacity=a->tracked_len/4096;
    a->dirty_regions=calloc(a->dirty_capacity,sizeof(*a->dirty_regions));
    CHECK(a->dirty_regions,"tracked region vector");
    tracked_arm(a);
    CHECK(tracked_scan(a)==0,"tracked initially clean");
    volatile unsigned char *p=a->base;unsigned char v=*p;*p=v^0x5a;
    CHECK(tracked_scan(a)==1&&a->dirty_regions[0].start==(uintptr_t)a->base&&
          a->dirty_regions[0].end==(uintptr_t)a->base+4096,"tracked first write detected");
    *p=v;tracked_arm(a);CHECK(tracked_scan(a)==0,"tracked selftest clean");
    fprintf(stderr,"TENSEI_TRACKED_READY pages=%zu verify=%d\n",a->dirty_capacity,(int)tracked_verify);
}
static void tracked_restore(arena *a,size_t len){
    CHECK(len>=a->tracked_len,"tracked range");
    uint64_t start=ns();
    size_t n=tracked_scan(a);tracked_scan_ns+=ns()-start;++tracked_scans;
    start=ns();
    for(size_t i=0;i<n;i++){
        struct page_region *r=&a->dirty_regions[i];
        size_t off=r->start-(uintptr_t)a->base,bytes=r->end-r->start;
        size_t copy=off<a->baseline?a->baseline-off:0;
        if(copy>bytes)copy=bytes;
        if(copy)memcpy(a->base+off,a->resident_image+off,copy);
        if(copy<bytes)memset(a->base+off+copy,0,bytes-copy);
        tracked_pages+=bytes/4096;
    }
    tracked_ranges+=n;
    if(len>a->tracked_len)CHECK(madvise(a->base+a->tracked_len,len-a->tracked_len,MADV_DONTNEED)==0,"tracked discard growth");
    tracked_copy_ns+=ns()-start;
    start=ns();tracked_arm(a);tracked_arm_ns+=ns()-start;
    // Independent full-image verification, every gate request and sampled
    // during timing. Failure terminates the experimental server.
    if(tracked_verify||((tracked_scans&1023)==1)){
        CHECK(memcmp(a->base,a->resident_image,a->baseline)==0,"tracked full-image mismatch");
        for(size_t i=a->baseline;i<a->tracked_len;i++)CHECK(a->base[i]==0,"tracked tail mismatch");
        CHECK(tracked_scan(a)==0,"tracked rearm mismatch");
        ++tracked_checks;
    }
}
static void tracked_release(arena *a){
    if(a->uffd<0)return;
    struct uffdio_range range={.start=(uintptr_t)a->base,.len=a->tracked_len};
    CHECK(ioctl(a->uffd,UFFDIO_UNREGISTER,&range)==0,"tracked unregister");
    close(a->uffd);close(a->pagemap);free(a->dirty_regions);
    a->uffd=a->pagemap=-1;
}
static void seal(arena *a,int id){
    CHECK(!EG(current_execute_data)&&!EG(exception),"idle capture");
    HashTable pcre_cache;
    CHECK(tensei_pcre_quiesce(&pcre_cache),"PCRE neutral snapshot");
    table_capture(&a->native_tables[0],CG(class_table));
    table_capture(&a->native_tables[1],CG(function_table));
    table_capture(&a->native_tables[2],EG(zend_constants));
    a->baseline=a->used;
    CHECK(a->baseline&&a->baseline<=CAPACITY,"baseline range");
    a->fd=memfd_create("isekai-zend-image",MFD_CLOEXEC|MFD_ALLOW_SEALING);
    CHECK(a->fd>=0&&ftruncate(a->fd,CAPACITY)==0,"memfd");
    for(size_t off=0;off<a->baseline;){
        ssize_t n=pwrite(a->fd,a->base+off,a->baseline-off,(off_t)off);
        if(n<0&&errno==EINTR)continue;
        CHECK(n>0,"write baseline");off+=(size_t)n;
    }
    CHECK(fcntl(a->fd,F_ADD_SEALS,F_SEAL_WRITE|F_SEAL_GROW|F_SEAL_SHRINK|F_SEAL_SEAL)==0,"seal baseline");
    a->tsrm_image=isekai_tsrm_capture(id);CHECK(a->tsrm_image,"TSRM image");
    // precision's per-world zend_ini_entry is persistently allocated.
    // Capture only the fixture-supported setting; other INI callbacks
    // and persistent pointers are explicitly not covered by this probe.
    a->precision_entry=zend_hash_str_find_ptr(EG(ini_directives),"precision",sizeof("precision")-1);
    CHECK(a->precision_entry&&a->precision_entry->modified&&a->precision_entry->value,"precision record");
    zend_string *v=a->precision_entry->value;
    CHECK(ZSTR_IS_INTERNED(v)||((uintptr_t)v>=(uintptr_t)a->base&&(uintptr_t)v<(uintptr_t)a->base+a->baseline),"precision value must be interned or owned by snapshot");
    a->precision_image=*a->precision_entry;
    a->gc_image=isekai_gc_capture();CHECK(a->gc_image,"external GC image");
    // OPcache runtime cache slots live in a persistent native table, not
    // the captured arena. Snapshot only initialized entries, not padding.
    a->map_static_size=zend_map_ptr_static_size;
    a->map_last=CG(map_ptr_last);
    size_t entries=a->map_static_size+a->map_last;
    CHECK(a->map_last<=CG(map_ptr_size)&&entries<=SIZE_MAX/sizeof(void*),"map table bounds");
    if(entries){
        CHECK(CG(map_ptr_real_base),"map table exists");
        a->map_image=malloc(entries*sizeof(void*));CHECK(a->map_image,"map image");
        memcpy(a->map_image,CG(map_ptr_real_base),entries*sizeof(void*));
    }
    // Replace exactly our own reserved mapping, not any external address.
    if(resident_reset){
        // Same virtual addresses as bootstrap; retain writable anonymous
        // pages. Sealed read-only image is a separate source for comparisons.
        void *p=mmap(NULL,a->baseline,PROT_READ,MAP_SHARED,a->fd,0);
        CHECK(p!=MAP_FAILED,"resident baseline map");
        a->resident_image=p;
    }else{
        void *p=mmap(a->base,CAPACITY,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_FIXED,a->fd,0);
        CHECK(p==a->base,"same-address private image");
    }
    if(tracked_reset)tracked_setup(a);
    CHECK(zend_mm_get_heap()==a->heap,"heap identity after mapping");
    fprintf(stderr,"ISEKAI_MEMORY_BASELINE world=%d heap_bytes=%zu tsrm_bytes=%zu\n",id,a->baseline,isekai_tsrm_image_size(a->tsrm_image));
}
static void create_with_boot(int id,const char *bootstrap,const char *function){
    arena *a=&worlds[id];reserve(a);arena *ptr=a;
    isekai_mm_arm(&handlers,&ptr,sizeof(ptr));
    CHECK(saker_tsrm_probe_create(id),"create detached TSRM");
    isekai_mm_arm(NULL,NULL,0);
    CHECK(saker_tsrm_probe_select(id),"select detached TSRM");
    a->heap=zend_mm_get_heap();
    CHECK((uintptr_t)a->heap>=(uintptr_t)a->base&&(uintptr_t)a->heap<(uintptr_t)a->base+CAPACITY,"heap in arena");
    a->marker=id;
    SG(server_context)=&a->marker;
    SG(options)|=SAPI_OPTION_NO_CHDIR;
    SG(request_info).request_method="GET";
    SG(request_info).request_uri="/neutral";
    SG(request_info).argc=0;SG(request_info).argv=NULL;
    CHECK(php_request_startup()==SUCCESS,"request startup");
    SG(headers_sent)=1;SG(request_info).no_headers=1;
    // Exercise memory-limit updates on the custom heap with assertions
    // enabled as well as in release; the limit must remain functional.
    eval_ok("if(ini_set('memory_limit','32M')===false||ini_get('memory_limit')!=='32M')throw new Exception('memory limit');","custom heap memory limit");
    eval_ok("if(ini_set('precision','14')===false)throw new Exception('precision');","neutral precision");
    eval_ok(bootstrap,"bootstrap");
    ZVAL_STRING(&a->callable,function);
    seal(a,id);
    CHECK(saker_tsrm_probe_select(-1),"root after capture");
}
static void create(int id){create_with_boot(id,boot,"snapshot_request");}
/* These modes operate only on the same committed anonymous arena.
 * No protection faults, hashes, approximate dirty detection, or untrusted
 * guesses. A byte-exact block equality test skips clean blocks. Bulk is
 * the minimal unconditional copy control. */
static void light_restore(arena *a,size_t len){
    size_t baseline_len=(a->baseline+4095)&~(size_t)4095;
    CHECK(baseline_len<=len,"light resident bounds");
    if(bulk_reset){
        memcpy(a->base,a->resident_image,a->baseline);
        resident_copied+=baseline_len/4096;
    }else{
        const size_t block=64*1024;
        for(size_t off=0;off<a->baseline;off+=block){
            size_t n=a->baseline-off<block?a->baseline-off:block;
            if(memcmp(a->base+off,a->resident_image+off,n)){
                // Coalesce the changed block, no per-page second comparison.
                memcpy(a->base+off,a->resident_image+off,n);
                resident_copied+=(n+4095)/4096;
            }
            resident_compared+=(n+4095)/4096;
        }
    }
    if(a->baseline<baseline_len)memset(a->base+a->baseline,0,baseline_len-a->baseline);
    if(len>baseline_len)CHECK(madvise(a->base+baseline_len,len-baseline_len,MADV_DONTNEED)==0,"light discard growth");
    // Complete independent comparison in correctness-only mode. Do not
    // run a redundant full comparison on every timed request.
    if(light_verify){
        CHECK(memcmp(a->base,a->resident_image,a->baseline)==0,"light full-image mismatch");
        ++light_checks;
    }
}
static void restore_world(int id){
    arena *a=&worlds[id];
    CHECK(!EG(current_execute_data)&&!EG(exception),"idle discard");
    uint64_t phase=restore_sample?ns():0;
    HashTable pcre_cache;
    CHECK(tensei_pcre_quiesce(&pcre_cache),"PCRE idle/cache boundary");
    // Private dirty pages revert to sealed file bytes (including zero tail).
    // No per-object traversal, allocator metadata reconstruction, or fork.
    // Restore the explicitly supported external regions before discarding
    // pages. A moved GC allocation is rejected, never resurrected.
    CHECK(isekai_gc_restore(a->gc_image),"GC buffer moved or active");
    CHECK(zend_hash_str_find_ptr(EG(ini_directives),"precision",sizeof("precision")-1)==a->precision_entry,"precision entry moved");
    *a->precision_entry=a->precision_image;
    table_restore(&a->native_tables[0],CG(class_table));
    table_restore(&a->native_tables[1],CG(function_table));
    table_restore(&a->native_tables[2],EG(zend_constants));
    // Never restore stale map allocation metadata after a realloc. Its
    // current pointer/capacity remain owned by Zend. Static offset layout
    // cannot change after the snapshot in this experiment.
    CHECK(zend_map_ptr_static_size==a->map_static_size,"map static layout changed");
    size_t map_last=CG(map_ptr_last),map_size=CG(map_ptr_size);
    void *map_real=CG(map_ptr_real_base),*map_base=CG(map_ptr_base);
    CHECK(map_last>=a->map_last&&map_last<=map_size,"map high water");
    CHECK(map_real||(!map_last&&!a->map_static_size),"map address");
    if(a->map_static_size+a->map_last)
        memcpy(map_real,a->map_image,(a->map_static_size+a->map_last)*sizeof(void*));
    if(map_last>a->map_last)
        memset((void**)map_real+a->map_static_size+a->map_last,0,(map_last-a->map_last)*sizeof(void*));
    if(restore_sample){restore_native_ns+=ns()-phase;phase=ns();}
    size_t len=(a->used+4095)&~(size_t)4095;
    if(block_reset||bulk_reset){
        light_restore(a,len);
    }else if(a->uffd>=0){
        tracked_restore(a,len);
    }else if(a->resident_image){
        // Compare only committed bootstrap pages, copy changed pages, discard
        // post-bootstrap anonymous growth. No pointer/object walks.
        size_t baseline_len=(a->baseline+4095)&~(size_t)4095;
        CHECK(baseline_len<=len,"resident baseline bounds");
        for(size_t off=0;off<baseline_len;off+=4096){
            size_t bytes=a->baseline-off<4096?a->baseline-off:4096;
            if(memcmp(a->base+off,a->resident_image+off,bytes)){
                memcpy(a->base+off,a->resident_image+off,bytes);
                ++resident_copied;
            }
            ++resident_compared;
        }
        if(a->baseline<baseline_len)memset(a->base+a->baseline,0,baseline_len-a->baseline);
        if(len>baseline_len)CHECK(madvise(a->base+baseline_len,len-baseline_len,MADV_DONTNEED)==0,"discard resident growth");
    }else CHECK(madvise(a->base,len,MADV_DONTNEED)==0,"discard private pages");
    if(restore_sample){restore_memory_ns+=ns()-phase;phase=ns();}
    a->used=a->baseline;
    CHECK(isekai_tsrm_restore(id,a->tsrm_image),"restore TSRM resource bytes");
    tensei_pcre_restore_cache(&pcre_cache);
    CG(map_ptr_real_base)=map_real;CG(map_ptr_base)=map_base;
    CG(map_ptr_size)=map_size;CG(map_ptr_last)=map_last;
    CHECK(zend_mm_get_heap()==a->heap&&!strcmp(SG(request_info).request_uri,"/neutral"),"restored heap/SAPI");
    if(restore_sample){restore_context_ns+=ns()-phase;++restore_samples;}
}
static void run(int id,int token,bool large,uint64_t *dispatch,uint64_t *reset){
    arena *a=&worlds[id];
    CHECK(saker_tsrm_probe_select(id),"select request");
    CHECK(zend_mm_get_heap()==a->heap&&SG(server_context)==&a->marker&&!strcmp(SG(request_info).request_uri,"/neutral"),"native baseline");
    SG(request_info).request_uri="/dirty";
    zval params[2],retval;ZVAL_LONG(&params[0],token);ZVAL_BOOL(&params[1],large);ZVAL_UNDEF(&retval);
    uint64_t start=ns();volatile int ok=0;
    zend_first_try{
        ok=call_user_function(EG(function_table),NULL,&a->callable,&retval,2,params)==SUCCESS&&!EG(exception)&&Z_TYPE(retval)==IS_LONG&&Z_LVAL(retval)==token;
    }zend_catch{ok=0;}zend_end_try();
    if(!ok&&EG(exception))fprintf(stderr,"ISEKAI_MEMORY_EXCEPTION class=%s token=%d\n",ZSTR_VAL(EG(exception)->ce->name),token);
    CHECK(ok,"mutate/verify PHP state");
    zval_ptr_dtor(&retval);
    *dispatch+=ns()-start;
    start=ns();restore_world(id);*reset+=ns()-start;
    CHECK(saker_tsrm_probe_select(-1),"root after discard");
}
static void destroy_worlds(int width){
    for(int i=width-1;i>=0;i--){
        arena *a=&worlds[i];
        CHECK(saker_tsrm_probe_select(i),"select for shutdown");
        tracked_release(a);
        zval_ptr_dtor(&a->callable);
        php_request_shutdown(NULL);
        SG(server_context)=NULL;
        CHECK(saker_tsrm_probe_select(-1),"root for shutdown");
        CHECK(saker_tsrm_probe_destroy(i),"destroy TSRM");
        free(a->tsrm_image);free(a->gc_image);free(a->map_image);for(int t=0;t<3;t++)free(a->native_tables[t].data);if(a->resident_image)CHECK(munmap((void*)a->resident_image,a->baseline)==0,"release resident image");CHECK(munmap(a->base,CAPACITY)==0,"release arena");close(a->fd);
    }
}
static void *owner_main(void *arg){
    owner_job *job=arg;
    const char *mode=getenv("TENSEI_RESET_MODE");
    tracked_reset=mode&&(!strcmp(mode,"tracked")||!strcmp(mode,"tracked-verified"));
    tracked_verify=tracked_reset;
    block_reset=mode&&!strcmp(mode,"resident-block");
    bulk_reset=mode&&!strcmp(mode,"resident-bulk");
    light_verify=block_reset||bulk_reset;
    resident_reset=tracked_reset||block_reset||bulk_reset||(mode&&!strcmp(mode,"resident"));
    CHECK(!mode||resident_reset||!strcmp(mode,"cow"),"synthetic reset mode");
    (void)ts_resource(0);
    SG(options)|=SAPI_OPTION_NO_CHDIR;
    CHECK(php_request_startup()==SUCCESS,"owner root startup");
    void *root=tsrm_get_ls_cache(),*heap=zend_mm_get_heap();
    for(int i=0;i<job->width;i++)create(i);
    // Reject a foreign address/image even when this owner selects a local slot.
    if(job->width>1){
        CHECK(saker_tsrm_probe_select(0),"wrong image probe");
        CHECK(!isekai_tsrm_restore(0,worlds[1].tsrm_image),"wrong world image rejected");
        CHECK(saker_tsrm_probe_select(-1),"root after wrong image");
    }
    barrier(&ready);
    int n=atomic_fetch_add(&active,1)+1;
    int old=atomic_load(&peak);
    while(n>old&&!atomic_compare_exchange_weak(&peak,&old,n)){}
    // All owner threads must enter the live measurement region before any
    // begins dispatch; each owns its TSRM slots and never migrates a world.
    barrier(&ready);
    uint64_t start=ns();
    for(int g=0;g<job->rounds;g++)for(int j=0;j<job->width;j++){
        int i=g%2?job->width-1-j:j;
        run(i,1+job->id*1000000+g*job->width+i,g%32==0,&job->dispatch,&job->reset);
        CHECK(tsrm_get_ls_cache()==root&&zend_mm_get_heap()==heap,"owner root untouched");
    }
    job->elapsed=ns()-start;
    atomic_fetch_sub(&active,1);
    barrier(&finished);
    eval_ok("if(isset($GLOBALS['snapshot_obj'])||class_exists('SnapshotObject',false))throw new Exception('owner root polluted');","owner root check");
    if(tracked_reset){
        CHECK(tracked_scans==(uint64_t)job->width*job->rounds&&tracked_checks==tracked_scans&&tracked_pages>0,"tracked synthetic coverage");
        fprintf(stderr,"TENSEI_TRACKED_SYNTHETIC_OK scans=%llu checks=%llu pages=%llu ranges=%llu\n",(unsigned long long)tracked_scans,(unsigned long long)tracked_checks,(unsigned long long)tracked_pages,(unsigned long long)tracked_ranges);
    }
    if(light_verify){
        CHECK(light_checks==(uint64_t)job->width*job->rounds,"light synthetic coverage");
        fprintf(stderr,"TENSEI_LIGHT_SYNTHETIC_OK checks=%llu\n",(unsigned long long)light_checks);
    }
    destroy_worlds(job->width);
    php_request_shutdown(NULL);
    SG(server_context)=NULL;
    ts_free_thread();
    fprintf(stderr,"ISEKAI_MEMORY_OWNER_OK owner=%d worlds=%d requests=%d dispatch_mean_us=%.3f reset_mean_us=%.3f\n",
        job->id,job->width,job->width*job->rounds,(double)job->dispatch/(job->width*job->rounds)/1000,(double)job->reset/(job->width*job->rounds)/1000);
    return NULL;
}
int main(int argc,char **argv){
    int width=argc>1?atoi(argv[1]):2,rounds=argc>2?atoi(argv[2]):512,owners=argc>3?atoi(argv[3]):1;
    CHECK(width>=1&&width<=4&&rounds>=1&&rounds<=100000&&owners>=1&&owners<=4,"bounds");
    CHECK(sysconf(_SC_PAGESIZE)==4096,"4k page size");
    php_embed_module.php_ini_ignore=1;
    CHECK(php_embed_init(1,argv)==SUCCESS,"embed startup");
    void *root=tsrm_get_ls_cache(),*heap=zend_mm_get_heap();
    CHECK(pthread_barrier_init(&ready,NULL,(unsigned)owners+1)==0,"ready barrier");
    CHECK(pthread_barrier_init(&finished,NULL,(unsigned)owners+1)==0,"finished barrier");
    owner_job jobs[4]={0};pthread_t threads[4];
    for(int i=0;i<owners;i++){
        jobs[i]=(owner_job){.id=i,.width=width,.rounds=rounds};
        CHECK(pthread_create(&threads[i],NULL,owner_main,&jobs[i])==0,"owner create");
    }
    barrier(&ready);barrier(&ready);
    uint64_t start=ns();
    barrier(&finished);
    uint64_t elapsed=ns()-start;
    CHECK(atomic_load(&peak)==owners&&atomic_load(&active)==0,"all owners entered and drained");
    uint64_t dispatch=0,reset=0;
    for(int i=0;i<owners;i++){
        CHECK(pthread_join(threads[i],NULL)==0,"owner join");
        dispatch+=jobs[i].dispatch;reset+=jobs[i].reset;
    }
    CHECK(pthread_barrier_destroy(&ready)==0&&pthread_barrier_destroy(&finished)==0,"barrier destroy");
    CHECK(tsrm_get_ls_cache()==root&&zend_mm_get_heap()==heap,"main root untouched");
    eval_ok("if(isset($GLOBALS['snapshot_obj'])||class_exists('SnapshotObject',false))throw new Exception('root polluted');","main root check");
    php_embed_shutdown();
    int total=width*rounds*owners;
    printf("ISEKAI_MEMORY_GATE_OK worlds=%d owners=%d requests=%d peak_owners=%d dispatch_mean_us=%.3f reset_mean_us=%.3f synthetic_ops_per_s=%.3f\n",
        width,owners,total,atomic_load(&peak),(double)dispatch/total/1000,(double)reset/total/1000,total*1e9/elapsed);
    return 0;
}
