/* Recreated from the supplied Tensekai-pagemap-lab.c.
 * Dedicated WP_ASYNC mappings, stable written sets, no PHP or sysctl.
 * Linux x86-64; no substitution of PAGE_IS_PRESENT for PAGE_IS_WRITTEN. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <linux/userfaultfd.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
#ifndef PAGEMAP_SCAN
struct page_region {uint64_t start,end,categories;};
struct pm_scan_arg {uint64_t size,flags,start,end,walk_end,vec,vec_len,max_pages,category_inverted,category_mask,category_anyof_mask,return_mask;};
#define PAGEMAP_SCAN _IOWR('f',16,struct pm_scan_arg)
#define PAGE_IS_WRITTEN (1ULL<<1)
#define PM_SCAN_CHECK_WPASYNC (1ULL<<1)
#endif
#ifndef UFFD_FEATURE_WP_ASYNC
#define UFFD_FEATURE_WP_ASYNC (1ULL<<15)
#endif
#ifndef UFFD_FEATURE_WP_UNPOPULATED
#define UFFD_FEATURE_WP_UNPOPULATED (1ULL<<13)
#endif
#ifndef UFFD_USER_MODE_ONLY
#define UFFD_USER_MODE_ONLY 1
#endif
enum {PAGE=4096,BLOCKS=12,ARMS=6};
static unsigned workers,loops;
static pthread_barrier_t barrier;
typedef struct {unsigned id,pages,dirty,ranges;uint64_t wall[BLOCKS][ARMS],cpu[BLOCKS][ARMS];} job;
static void check(int x,const char *s){if(!x){fprintf(stderr,"WP_LAB_FAIL %s errno=%d\n",s,errno);exit(1);}}
static void sync_all(void){int r=pthread_barrier_wait(&barrier);check(!r||r==PTHREAD_BARRIER_SERIAL_THREAD,"barrier");}
static uint64_t ns(clockid_t id){struct timespec t;check(!clock_gettime(id,&t),"clock");return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static unsigned cap(job *j,int a){unsigned c[]={64,128,256,341,342,j->pages};return c[a];}
static unsigned offset(job *j,unsigned i){return i*j->pages/j->ranges;}
static unsigned count(job *j,unsigned i){return j->dirty/j->ranges+(i<j->dirty%j->ranges);}
static void verify(job *j,struct page_region *v,uintptr_t base){
 for(unsigned i=0;i<j->ranges;i++){uintptr_t a=base+offset(j,i)*PAGE;check(v[i].start==a&&v[i].end==a+count(j,i)*PAGE&&v[i].categories==PAGE_IS_WRITTEN,"exact ranges");}
}
static void *run(void *arg){
 job *j=arg;size_t len=j->pages*PAGE;unsigned char *p=mmap(NULL,len,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);check(p!=MAP_FAILED,"mmap");
 check(!madvise(p,len,MADV_NOHUGEPAGE),"no huge");memset(p,0x33,len);
 int fd=(int)syscall(SYS_userfaultfd,O_CLOEXEC|O_NONBLOCK|UFFD_USER_MODE_ONLY),pm=open("/proc/self/pagemap",O_RDONLY|O_CLOEXEC);check(fd>=0&&pm>=0,"userfaultfd/pagemap");
 uint64_t features=UFFD_FEATURE_WP_ASYNC|UFFD_FEATURE_WP_UNPOPULATED;struct uffdio_api api={.api=UFFD_API,.features=features};check(!ioctl(fd,UFFDIO_API,&api)&&(api.features&features)==features,"WP_ASYNC");
 struct uffdio_register reg={.range={.start=(uintptr_t)p,.len=len},.mode=UFFDIO_REGISTER_MODE_WP};check(!ioctl(fd,UFFDIO_REGISTER,&reg),"register");
 struct uffdio_writeprotect arm={.range=reg.range,.mode=UFFDIO_WRITEPROTECT_MODE_WP};check(!ioctl(fd,UFFDIO_WRITEPROTECT,&arm),"arm");
 struct page_region *vec=calloc(j->pages,sizeof(*vec));check(vec!=NULL,"vec");
 struct pm_scan_arg s={.size=sizeof(s),.flags=PM_SCAN_CHECK_WPASYNC,.start=(uintptr_t)p,.end=(uintptr_t)p+len,.vec=(uintptr_t)vec,.vec_len=j->pages,.category_mask=PAGE_IS_WRITTEN,.return_mask=PAGE_IS_WRITTEN};
 check(ioctl(pm,PAGEMAP_SCAN,&s)==0&&s.walk_end==s.end,"clean");
 for(unsigned i=0;i<j->ranges;i++)for(unsigned k=0;k<count(j,i);k++)((volatile unsigned char*)p)[(offset(j,i)+k)*PAGE]=0x5a;
 s.vec_len=8;s.walk_end=0;check(ioctl(pm,PAGEMAP_SCAN,&s)==8&&s.walk_end>s.start&&s.walk_end<s.end,"short prefix");
 s.vec_len=j->pages;s.walk_end=0;check(ioctl(pm,PAGEMAP_SCAN,&s)==(int)j->ranges&&s.walk_end==s.end,"complete retry");verify(j,vec,(uintptr_t)p);
 for(int b=0;b<BLOCKS;b++)for(int i=0;i<ARMS;i++){
  int a=b<ARMS?(i+b)%ARMS:(ARMS-1-i+b)%ARMS;s.vec_len=cap(j,a);
  for(int k=0;k<32;k++){s.walk_end=0;check(ioctl(pm,PAGEMAP_SCAN,&s)==(int)j->ranges&&s.walk_end==s.end,"warm");}
  sync_all();uint64_t t=ns(CLOCK_MONOTONIC),c=ns(CLOCK_THREAD_CPUTIME_ID);
  for(unsigned k=0;k<loops;k++){s.walk_end=0;check(ioctl(pm,PAGEMAP_SCAN,&s)==(int)j->ranges&&s.walk_end==s.end,"timed");}
  j->cpu[b][a]=ns(CLOCK_THREAD_CPUTIME_ID)-c;j->wall[b][a]=ns(CLOCK_MONOTONIC)-t;
  verify(j,vec,(uintptr_t)p);sync_all();
 }
 check(!ioctl(fd,UFFDIO_UNREGISTER,&reg.range),"unregister");close(fd);close(pm);free(vec);check(!munmap(p,len),"munmap");return NULL;
}
int main(int argc,char **argv){
 if(argc!=4||strcmp(argv[1],"--wp")||((workers=(unsigned)atoi(argv[2]))!=1&&workers!=2&&workers!=4)||(loops=(unsigned)atoi(argv[3]))<10||loops>100000)return 2;
 check(sysconf(_SC_PAGESIZE)==PAGE,"page size");check(!pthread_barrier_init(&barrier,NULL,workers),"barrier init");
 puts("mode,threads,pages,changed,ranges,block,thread,vec_len,iterations,wall_ns,cpu_ns");
 for(int big=0;big<2;big++){
  pthread_t t[4];job j[4]={0};
  for(unsigned i=0;i<workers;i++){j[i]=(job){.id=i,.pages=big?1024:512,.dirty=big?70:39,.ranges=big?39:12};check(!pthread_create(&t[i],NULL,run,&j[i]),"create");}
  for(unsigned i=0;i<workers;i++)check(!pthread_join(t[i],NULL),"join");
  for(int b=0;b<BLOCKS;b++)for(int a=0;a<ARMS;a++)for(unsigned i=0;i<workers;i++)printf("wp,%u,%u,%u,%u,%d,%u,%u,%u,%.2f,%.2f\n",workers,j[i].pages,j[i].dirty,j[i].ranges,b,i,cap(&j[i],a),loops,(double)j[i].wall[b][a]/loops,(double)j[i].cpu[b][a]/loops);
 }
 check(!pthread_barrier_destroy(&barrier),"barrier destroy");return 0;
}
