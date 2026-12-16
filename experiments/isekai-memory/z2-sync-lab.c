/* Standalone synchronous UFFD epoch experiment. No Zend state or production integration. */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <stdatomic.h>
#include <poll.h>
#include <sys/mman.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <fcntl.h>
#include <linux/userfaultfd.h>
#include <time.h>
#include <sys/resource.h>
#define P 4096
#define N 512
#define C(x) do{if(!(x)){perror(#x);_Exit(1);}}while(0)
static unsigned char *base,*image;
static _Atomic uint64_t bits[N/64];
static int fd;
static _Atomic int stop;
static void protect(uintptr_t start,size_t len,int on){
 struct uffdio_writeprotect w={.range={.start=start,.len=len},.mode=on?UFFDIO_WRITEPROTECT_MODE_WP:0};
 C(ioctl(fd,UFFDIO_WRITEPROTECT,&w)==0);
}
static void *handler(void *unused){
 (void)unused;
 while(!atomic_load(&stop)){
  struct pollfd p={.fd=fd,.events=POLLIN};int n=poll(&p,1,50);C(n>=0);if(!n)continue;
  struct uffd_msg m;C(read(fd,&m,sizeof(m))==sizeof(m));
  C(m.event==UFFD_EVENT_PAGEFAULT&&(m.arg.pagefault.flags&UFFD_PAGEFAULT_FLAG_WP));
  uintptr_t a=m.arg.pagefault.address&~(uintptr_t)(P-1);
  C(a>=(uintptr_t)base&&a<(uintptr_t)base+N*P);
  size_t i=(a-(uintptr_t)base)/P;
  atomic_fetch_or_explicit(&bits[i/64],UINT64_C(1)<<(i%64),memory_order_release);
  protect(a,P,0);
 }
 return NULL;
}
int main(void){
 C(sysconf(_SC_PAGESIZE)==P);
 base=mmap(NULL,N*P,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);C(base!=MAP_FAILED);
 image=malloc(N*P);C(image);memset(base,17,N*P);memcpy(image,base,N*P);
 fd=syscall(SYS_userfaultfd,O_CLOEXEC|O_NONBLOCK|UFFD_USER_MODE_ONLY);C(fd>=0);
 struct uffdio_api api={.api=UFFD_API,.features=UFFD_FEATURE_PAGEFAULT_FLAG_WP};C(ioctl(fd,UFFDIO_API,&api)==0);C(api.features&UFFD_FEATURE_PAGEFAULT_FLAG_WP);
 struct uffdio_register reg={.range={.start=(uintptr_t)base,.len=N*P},.mode=UFFDIO_REGISTER_MODE_WP};C(ioctl(fd,UFFDIO_REGISTER,&reg)==0);
 pthread_t t;C(!pthread_create(&t,NULL,handler,NULL));
 for(unsigned verify=0;verify<=1;verify++) for(unsigned k=8;k<=1024;k*=2){
  protect((uintptr_t)base,N*P,1);for(unsigned i=0;i<N/64;i++)atomic_store(&bits[i],0);
  struct timespec a,b,c,d;clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&c);clock_gettime(CLOCK_MONOTONIC,&a);
  for(unsigned job=0;job<4*k;job++){
   for(unsigned j=0;j<48;j++){unsigned p=(j*7+job%13)%N;volatile unsigned char *v=base+p*P;*v^=0x5a;C(atomic_load_explicit(&bits[p/64],memory_order_acquire)&(UINT64_C(1)<<(p%64)));}
   for(unsigned i=0;i<N;i++)if(atomic_load_explicit(&bits[i/64],memory_order_acquire)&(UINT64_C(1)<<(i%64)))memcpy(base+i*P,image+i*P,P);
   if(verify)C(!memcmp(base,image,N*P));
   if((job+1)%k==0){protect((uintptr_t)base,N*P,1);for(unsigned i=0;i<N/64;i++)atomic_store(&bits[i],0);}
  }
  clock_gettime(CLOCK_MONOTONIC,&b);clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&d);C(!memcmp(base,image,N*P));
  printf("Z2_SYNC_COST verify=%u K=%u jobs=%u wall_us=%.3f cpu_us=%.3f\n",verify,k,4*k,((b.tv_sec-a.tv_sec)*1e6+(b.tv_nsec-a.tv_nsec)/1e3)/(4*k),((d.tv_sec-c.tv_sec)*1e6+(d.tv_nsec-c.tv_nsec)/1e3)/(4*k));
 }
 atomic_store(&stop,1);C(!pthread_join(t,NULL));close(fd);munmap(base,N*P);free(image);
}
