/* CI-only causal experiment. Exact same PHP dispatcher, Zend SDK and
 * tracked restore as HTTP; no network, Rust queue, or IPC in timed path. */
#include "http.c"
#include <sched.h>
#include <inttypes.h>
static const char *sync_dir,*expected;
static size_t expected_len;
static atomic_uint booted;
typedef struct {unsigned id;int cpu;uint64_t jobs,wall,cpu_ns;} direct_job;
static void path_for(char *buf,size_t n,const char *name,unsigned id){
    CHECK(snprintf(buf,n,"%s/%s-%u",sync_dir,name,id)>0,"sync path");
}
static void marker(const char *name,unsigned id){
    char path[4096];path_for(path,sizeof(path),name,id);
    FILE *f=fopen(path,"w");CHECK(f,"marker");CHECK(fclose(f)==0,"marker close");
}
static void wait_marker(const char *name,unsigned id){
    char path[4096];path_for(path,sizeof(path),name,id);
    uint64_t until=ns()+UINT64_C(120000000000);
    while(access(path,F_OK)!=0){CHECK(ns()<until,"marker deadline");usleep(1000);}
}
static uint64_t cpu_now(void){
    struct timespec t;CHECK(clock_gettime(CLOCK_THREAD_CPUTIME_ID,&t)==0,"thread CPU");
    return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;
}
static void request(uint32_t window){
    unsigned char body[65536],headers[16384];
    http_reply out={.body=body,.headers=headers,.body_cap=sizeof(body),.header_cap=sizeof(headers)};
    static const unsigned char method[]="GET",uri[]="/probe?bench=1",host[]="host",localhost[]="127.0.0.1";
    http_header h={.name={host,sizeof(host)-1},.value={localhost,sizeof(localhost)-1}};
    CHECK(tensei_http_request((span){method,sizeof(method)-1},(span){uri,sizeof(uri)-1},(span){(const unsigned char*)"",0},&h,1,&out,window)==1,"direct dispatch");
    CHECK(out.status==200&&out.body_len==expected_len&&!memcmp(out.body,expected,expected_len),"direct response equality");
}
static void *direct_owner(void *arg){
    direct_job *j=arg;
    if(j->cpu>=0){cpu_set_t cp;CPU_ZERO(&cp);CPU_SET(j->cpu,&cp);CHECK(!pthread_setaffinity_np(pthread_self(),sizeof(cp),&cp),"pin owner");}
    CHECK(tensei_owner_init(j->id)==1,"direct owner");
    for(unsigned i=0;i<256;i++)request(0);
    atomic_fetch_add(&booted,1);marker("ready",j->id);
    wait_marker("start",0);
    char path[4096];path_for(path,sizeof(path),"start",0);FILE *f=fopen(path,"r");CHECK(f,"start");
    uint64_t start,end;CHECK(fscanf(f,"%" SCNu64 " %" SCNu64,&start,&end)==2&&end>start,"start time");fclose(f);
    while(ns()<start)usleep(100);
    uint64_t t=ns(),cpu=cpu_now();
    while(ns()<end){request(1);++j->jobs;}
    j->wall=ns()-t;j->cpu_ns=cpu_now()-cpu;
    CHECK(j->jobs>0,"direct timed jobs");
    fprintf(stderr,"TENSEI_DIRECT owner=%u pid=%ld cpu_pin=%d jobs=%llu wall_ns=%llu cpu_ns=%llu\n",j->id,(long)getpid(),j->cpu,(unsigned long long)j->jobs,(unsigned long long)j->wall,(unsigned long long)j->cpu_ns);
    marker("done",j->id);wait_marker("release",0);
    tensei_owner_end();return NULL;
}
int main(int argc,char **argv){
    CHECK(argc==7,"direct arguments: ini sync_dir first_id owners expected pin");
    sync_dir=argv[2];unsigned first=(unsigned)atoi(argv[3]),owners=(unsigned)atoi(argv[4]);
    expected=argv[5];expected_len=strlen(expected);bool pin=!strcmp(argv[6],"1");
    CHECK(owners>=1&&owners<=4&&first+owners<=4,"direct owner count");
    CHECK(getenv("TENSEI_TRACKED_EPOCH")&&!strcmp(getenv("TENSEI_TRACKED_EPOCH"),"32"),"K32 control");
    CHECK(getenv("TENSEI_RESET_MODE")&&!strcmp(getenv("TENSEI_RESET_MODE"),"tracked"),"tracked only");
    cpu_set_t allowed;CHECK(!sched_getaffinity(0,sizeof(allowed),&allowed),"affinity");
    int cpus[CPU_SETSIZE],count=0;for(int i=0;i<CPU_SETSIZE;i++)if(CPU_ISSET(i,&allowed))cpus[count++]=i;
    CHECK(count>=first+owners,"CPU budget");
    CHECK(tensei_global_init(argv[1])==1,"global SDK");
    pthread_t threads[4];direct_job jobs[4]={0};
    for(unsigned i=0;i<owners;i++){
        jobs[i]=(direct_job){.id=first+i,.cpu=pin?cpus[first+i]:-1};
        CHECK(!pthread_create(&threads[i],NULL,direct_owner,&jobs[i]),"owner create");
        uint64_t until=ns()+UINT64_C(90000000000);
        while(atomic_load(&booted)<i+1){CHECK(ns()<until,"boot deadline");usleep(1000);}
    }
    for(unsigned i=0;i<owners;i++)CHECK(!pthread_join(threads[i],NULL),"owner join");
    tensei_global_end();return 0;
}
