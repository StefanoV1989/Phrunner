#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include <time.h>
#include <signal.h>

/* Synthetic ownership experiment only. No Zend pointer or runtime changes.
 * All permanent writes are restored before the temporary domain is reset.
 * A generation-tagged handle is NOT a substitute for auditing raw C pointers. */
enum { PAGE=4096, BASE_PAGES=48, TEMP_PAGES=64, SLOTS=217, JOBS=12000 };
#define CHECK(x) do { if(!(x)){fprintf(stderr,"FAIL %s:%d %s\n",__FILE__,__LINE__,#x);abort();} } while(0)
typedef struct {size_t offset,length;uint64_t generation;} handle;
typedef struct {
    unsigned char *base,*snapshot,*temp,*zeros;
    size_t used;
    uint64_t generation;
    int active,mode;
} world;
typedef struct {int mode,id,verify;uint64_t cpu,checksum;} job;
static pthread_barrier_t ready;
static uint64_t ns(clockid_t clock){
    struct timespec t;CHECK(clock_gettime(clock,&t)==0);
    return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;
}
static unsigned char *mapping(size_t n){
    void *p=mmap(NULL,n,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    CHECK(p!=MAP_FAILED);return p;
}
static void open_world(world *w,int mode){
    memset(w,0,sizeof(*w));w->mode=mode;
    w->base=mapping(BASE_PAGES*PAGE);w->snapshot=mapping(BASE_PAGES*PAGE);
    w->temp=mapping(TEMP_PAGES*PAGE);w->zeros=mapping(TEMP_PAGES*PAGE);
    memset(w->base,0x5a,BASE_PAGES*PAGE);
    /* Simulate neutral external pointer fields in the permanent image. */
    memset(w->base,0,sizeof(handle));memcpy(w->snapshot,w->base,BASE_PAGES*PAGE);
    w->generation=1;
    if(mode==2)CHECK(mprotect(w->temp,TEMP_PAGES*PAGE,PROT_NONE)==0);
}
static void begin(world *w){
    CHECK(!w->active&&!w->used);
    if(w->mode==2)CHECK(mprotect(w->temp,TEMP_PAGES*PAGE,PROT_READ|PROT_WRITE)==0);
    w->active=1;
}
static handle allocate(world *w,size_t len){
    CHECK(w->active&&len&&len<=TEMP_PAGES*PAGE-w->used);
    handle h={w->used,len,w->generation};w->used+=(len+15)&~(size_t)15;
    CHECK(w->used<=TEMP_PAGES*PAGE);return h;
}
static unsigned char *resolve(world *w,handle h){
    if(!w->active||h.generation!=w->generation||!h.length||
       h.offset>w->used||h.length>w->used-h.offset)return NULL;
    return w->temp+h.offset;
}
static void reset(world *w,size_t dirty,int verify){
    CHECK(w->active&&dirty<=BASE_PAGES);
    // Restore every modified permanent page, including stored handles.
    memcpy(w->base,w->snapshot,dirty*PAGE);
    size_t touched=(w->used+PAGE-1)&~(size_t)(PAGE-1);
    if(w->mode==0)memcpy(w->temp,w->zeros,touched);
    else CHECK(madvise(w->temp,touched,MADV_DONTNEED)==0);
    if(verify){
        CHECK(!memcmp(w->base,w->snapshot,BASE_PAGES*PAGE));
        CHECK(!memcmp(w->temp,w->zeros,TEMP_PAGES*PAGE));
    }
    w->used=0;w->active=0;
    CHECK(w->generation!=UINT64_MAX);++w->generation;
    if(w->mode==2)CHECK(mprotect(w->temp,TEMP_PAGES*PAGE,PROT_NONE)==0);
}
static void close_world(world *w){
    CHECK(!w->active);CHECK(munmap(w->base,BASE_PAGES*PAGE)==0);
    CHECK(munmap(w->snapshot,BASE_PAGES*PAGE)==0);
    CHECK(munmap(w->temp,TEMP_PAGES*PAGE)==0);
    CHECK(munmap(w->zeros,TEMP_PAGES*PAGE)==0);
}
static void *worker(void *arg){
    job *j=arg;world w;open_world(&w,j->mode);
    int rc=pthread_barrier_wait(&ready);CHECK(rc==0||rc==PTHREAD_BARRIER_SERIAL_THREAD);
    uint64_t start=ns(CLOCK_THREAD_CPUTIME_ID),checksum=0;
    for(unsigned n=0;n<JOBS;n++){
        begin(&w);
        size_t dirty= n%32==0 ? BASE_PAGES:12;
        for(size_t p=0;p<dirty;p++)w.base[p*PAGE+64]=(unsigned char)n;
        handle saved={0};
        for(unsigned i=0;i<SLOTS;i++){
            const size_t sizes[]={32,64,128,256,512};
            size_t len=sizes[(n+i)%5];
            if(n%32==0)len*=2;
            handle h=allocate(&w,len);unsigned char *p=resolve(&w,h);CHECK(p);
            memset(p,(unsigned char)(n+i),len);
            checksum+=((volatile unsigned char*)p)[len-1];
            if(i==0)saved=h;
        }
        memcpy(w.base,&saved,sizeof(saved));
        CHECK(resolve(&w,saved)!=NULL);
        reset(&w,dirty,j->verify||n%128==0);
        CHECK(!resolve(&w,saved));
        // Verify a stale logical reference still fails during the next reuse.
        begin(&w);CHECK(!resolve(&w,saved));w.active=0;
        if(w.mode==2)CHECK(mprotect(w.temp,TEMP_PAGES*PAGE,PROT_NONE)==0);
    }
    j->cpu=ns(CLOCK_THREAD_CPUTIME_ID)-start;j->checksum=checksum;
    close_world(&w);return NULL;
}
static void negative_guard(void){
    world w;open_world(&w,2);begin(&w);
    handle h=allocate(&w,32);unsigned char *raw=resolve(&w,h);CHECK(raw);
    *raw=7;reset(&w,1,1);
    pid_t p=fork();CHECK(p>=0);
    if(!p){volatile unsigned char x=*raw;(void)x;_exit(0);}
    int status;CHECK(waitpid(p,&status,0)==p);
    CHECK(WIFSIGNALED(status)&&(WTERMSIG(status)==SIGSEGV||WTERMSIG(status)==SIGBUS));
    close_world(&w);puts("Z28_STALE_RAW_GUARD_OK");
}
int main(int argc,char **argv){
    CHECK(sysconf(_SC_PAGESIZE)==PAGE);negative_guard();
    int owners=argc>1?atoi(argv[1]):4;CHECK(owners==1||owners==4);
    for(int verify=1;verify>=0;verify--){
        uint64_t expected=0;
        for(int block=0;block<(verify?1:6);block++){
            for(int rank=0;rank<3;rank++){
                int mode=(block+rank)%3;
                pthread_t threads[4];job jobs[4]={0};
                CHECK(pthread_barrier_init(&ready,NULL,owners+1)==0);
                for(int i=0;i<owners;i++){jobs[i]=(job){.mode=mode,.id=i,.verify=verify};CHECK(pthread_create(&threads[i],NULL,worker,&jobs[i])==0);}
                uint64_t start=ns(CLOCK_MONOTONIC);int rc=pthread_barrier_wait(&ready);CHECK(rc==0||rc==PTHREAD_BARRIER_SERIAL_THREAD);
                uint64_t cpu=0,checksum=0;
                for(int i=0;i<owners;i++){CHECK(pthread_join(threads[i],NULL)==0);cpu+=jobs[i].cpu;checksum+=jobs[i].checksum;}
                uint64_t wall=ns(CLOCK_MONOTONIC)-start;CHECK(pthread_barrier_destroy(&ready)==0);
                if(!expected)expected=checksum;
                CHECK(checksum==expected);
                printf("Z28_RESULT owners=%d verify=%d block=%d mode=%d jobs=%d cpu_ns=%llu wall_ns=%llu checksum=%llu\n",owners,verify,block,mode,owners*JOBS,(unsigned long long)cpu,(unsigned long long)wall,(unsigned long long)checksum);
                fflush(stdout);
            }
        }
    }
    puts("Z28_LAB_OK");return 0;
}
