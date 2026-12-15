/* Disposable Linux fork/Copy-on-Write proof of concept. No Rust/Tokio or
 * DB pool is initialized in the master. A child handles exactly one job. */
#define _GNU_SOURCE
#include "php.h"
#include "sapi/embed/php_embed.h"
#include "zend_API.h"
#include "zend_exceptions.h"
#include <dirent.h>
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <sys/resource.h>
#include <stdint.h>
#include <time.h>

static volatile sig_atomic_t stopping;
static pid_t original_master;
static int fork_ready;
static uint64_t fork_calls,fork_ns,reap_calls,child_user_us,child_sys_us,child_minor,child_major;
static uint64_t now_ns(void){
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0)abort();
    return (uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;
}
static uint64_t timeval_us(struct timeval t){
    return (uint64_t)t.tv_sec*1000000ull+(uint64_t)t.tv_usec;
}
static void stop_handler(int signal_number) { (void)signal_number; stopping=1; }
static int single_thread(void) {
    DIR *d=opendir("/proc/self/task");
    if(!d)return 0;
    unsigned n=0;struct dirent *e;
    while((e=readdir(d)))if(e->d_name[0]!='.')++n;
    closedir(d);
    return n==1;
}
static int no_external_sockets(void) {
    DIR *d=opendir("/proc/self/fd");if(!d)return 0;
    struct dirent *e;int ok=1;
    while((e=readdir(d))) {
        char *end=NULL;long fd=strtol(e->d_name,&end,10);
        if(!end||*end||fd<3||fd==dirfd(d))continue;
        char path[128],target[512];
        snprintf(path,sizeof(path),"/proc/self/fd/%ld",fd);
        ssize_t n=readlink(path,target,sizeof(target)-1);
        if(n<0){ok=0;break;}target[n]=0;
        if(!strncmp(target,"socket:",7)||!strncmp(target,"pipe:",5)||!strncmp(target,"anon_inode:",11)){ok=0;break;}
    }
    closedir(d);return ok;
}
ZEND_BEGIN_ARG_INFO_EX(ai_none,0,0,0)
ZEND_END_ARG_INFO()
ZEND_BEGIN_ARG_INFO_EX(ai_kill,0,0,1)
    ZEND_ARG_TYPE_INFO(0,pid,IS_LONG,0)
ZEND_END_ARG_INFO()
PHP_FUNCTION(isekai_snapshot_arm) {
    ZEND_PARSE_PARAMETERS_NONE();
    if(getpid()!=original_master||fork_ready||!single_thread()||!no_external_sockets()){
        zend_throw_error(NULL,"Snapshot master is not a neutral single-threaded process without inherited sockets");
        RETURN_THROWS();
    }
    struct sigaction sa={0};sa.sa_handler=stop_handler;sigemptyset(&sa.sa_mask);
    if(sigaction(SIGTERM,&sa,NULL)||sigaction(SIGINT,&sa,NULL)){
        zend_throw_error(NULL,"Snapshot signal setup failed");RETURN_THROWS();
    }
    fork_ready=1;RETURN_TRUE;
}
PHP_FUNCTION(isekai_snapshot_fork) {
    ZEND_PARSE_PARAMETERS_NONE();
    if(stopping&&getpid()==original_master)RETURN_LONG(-1);
    if(!fork_ready||getpid()!=original_master){
        zend_throw_error(NULL,"Fork outside snapshot master");RETURN_THROWS();
    }
    uint64_t start=now_ns();
    pid_t p=fork();
    if(p>0){++fork_calls;fork_ns+=now_ns()-start;}
    if(p<0){zend_throw_error(NULL,"Snapshot fork failed");RETURN_THROWS();}
    if(p==0){
        struct sigaction sa={0};sa.sa_handler=SIG_DFL;sigemptyset(&sa.sa_mask);
        if(sigaction(SIGTERM,&sa,NULL)||sigaction(SIGINT,&sa,NULL)||
           prctl(PR_SET_PDEATHSIG,SIGTERM)||getppid()!=original_master)_exit(111);
        stopping=0;fork_ready=0;
    }
    RETURN_LONG(p);
}
PHP_FUNCTION(isekai_snapshot_wait) {
    ZEND_PARSE_PARAMETERS_NONE();
    if(getpid()!=original_master){zend_throw_error(NULL,"Wait outside master");RETURN_THROWS();}
    int status=0;struct rusage usage={0};
    pid_t p=wait4(-1,&status,0,&usage);
    if(p<0&&errno==EINTR)RETURN_NULL();
    if(p<0){zend_throw_error(NULL,"Snapshot waitpid failed");RETURN_THROWS();}
    ++reap_calls;child_user_us+=timeval_us(usage.ru_utime);child_sys_us+=timeval_us(usage.ru_stime);
    child_minor+=(uint64_t)usage.ru_minflt;child_major+=(uint64_t)usage.ru_majflt;
    array_init(return_value);add_assoc_long(return_value,"pid",p);
    add_assoc_long(return_value,"status",WIFEXITED(status)?WEXITSTATUS(status):128+WTERMSIG(status));
}
PHP_FUNCTION(isekai_snapshot_stopping) { ZEND_PARSE_PARAMETERS_NONE();RETURN_BOOL(stopping); }
PHP_FUNCTION(isekai_snapshot_pid) { ZEND_PARSE_PARAMETERS_NONE();RETURN_LONG(getpid()); }
PHP_FUNCTION(isekai_snapshot_kill) {
    zend_long pid;ZEND_PARSE_PARAMETERS_START(1,1)Z_PARAM_LONG(pid)ZEND_PARSE_PARAMETERS_END();
    if(getpid()!=original_master||pid<=1){zend_throw_error(NULL,"Invalid snapshot child");RETURN_THROWS();}
    RETURN_BOOL(kill((pid_t)pid,SIGTERM)==0||errno==ESRCH);
}
// Bare fork/exit floor after the same real framework bootstrap. No request
// runs in these children; this is not an HTTP throughput benchmark.
PHP_FUNCTION(isekai_snapshot_fork_floor) {
    ZEND_PARSE_PARAMETERS_NONE();
    if(!fork_ready||getpid()!=original_master){zend_throw_error(NULL,"Fork floor outside master");RETURN_THROWS();}
    const unsigned count=128;
    uint64_t start=now_ns(),spawn=0;
    for(unsigned i=0;i<count;i++){
        uint64_t t=now_ns();pid_t pid=fork();
        if(pid==0)_exit(0);
        if(pid<0){zend_throw_error(NULL,"Fork floor failed");RETURN_THROWS();}
        spawn+=now_ns()-t;
        int status=0;pid_t got;
        do{got=waitpid(pid,&status,0);}while(got<0&&errno==EINTR);
        if(got!=pid||!WIFEXITED(status)||WEXITSTATUS(status)!=0){zend_throw_error(NULL,"Fork floor child failed");RETURN_THROWS();}
    }
    fprintf(stderr,"ISEKAI_SNAPSHOT_FORK_FLOOR count=%u fork_mean_us=%.3f fork_exit_wait_mean_us=%.3f\n",count,(double)spawn/count/1000.0,(double)(now_ns()-start)/count/1000.0);
    RETURN_NULL();
}
static const zend_function_entry functions[]={
    PHP_FE(isekai_snapshot_arm,ai_none)
    PHP_FE(isekai_snapshot_fork_floor,ai_none)
    PHP_FE(isekai_snapshot_fork,ai_none)
    PHP_FE(isekai_snapshot_wait,ai_none)
    PHP_FE(isekai_snapshot_stopping,ai_none)
    PHP_FE(isekai_snapshot_pid,ai_none)
    PHP_FE(isekai_snapshot_kill,ai_kill)
    PHP_FE_END
};
int main(int argc,char **argv) {
    if(argc!=3||!getenv("GITHUB_ACTIONS")||strcmp(getenv("GITHUB_ACTIONS"),"true")){
        fprintf(stderr,"CI-only snapshot master: master php.ini master.php\n");return 2;
    }
    original_master=getpid();
    const char *exit_mode=getenv("ISEKAI_SNAPSHOT_EXIT_MODE");
    if(!exit_mode)exit_mode="full";
    if(strcmp(exit_mode,"full")&&strcmp(exit_mode,"request")&&strcmp(exit_mode,"raw-diagnostic"))return 2;
    php_embed_module.php_ini_path_override=argv[1];
    php_embed_module.php_ini_ignore_cwd=1;
    if(php_embed_init(1,argv)==FAILURE)return 2;
    int ok=0;
    zend_first_try {
        if(zend_register_functions(NULL,functions,NULL,MODULE_TEMPORARY)==SUCCESS){
            zend_file_handle file;
            zend_stream_init_filename(&file,argv[2]);
            ok=php_execute_script(&file)&&!EG(exception);
            zend_destroy_file_handle(&file);
        }
    } zend_catch {ok=0;} zend_end_try();
    if(getpid()!=original_master){
        // This experiment has only stateless synthetic fixtures. Never
        // bypass application shutdown in a real application. Request-only
        // still runs PHP request shutdown callbacks and destructors; it
        // omits process/module teardown. Raw is explicitly timing-only.
        if(ok&&!strcmp(exit_mode,"raw-diagnostic"))_exit(0);
        if(ok&&!strcmp(exit_mode,"request")){
            php_request_shutdown(NULL);
            _exit(0);
        }
    }else{
        fprintf(stderr,"ISEKAI_SNAPSHOT_LIFECYCLE mode=%s fork_calls=%llu fork_ns=%llu reaps=%llu child_user_us=%llu child_sys_us=%llu minor_faults=%llu major_faults=%llu\n",exit_mode,
            (unsigned long long)fork_calls,(unsigned long long)fork_ns,(unsigned long long)reap_calls,
            (unsigned long long)child_user_us,(unsigned long long)child_sys_us,
            (unsigned long long)child_minor,(unsigned long long)child_major);
    }
    php_embed_shutdown();
    return ok?0:1;
}
