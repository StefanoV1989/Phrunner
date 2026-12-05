/* Diagnostic only: GNU linker wrapping for the embedded PHP/libpq boundary.
 * No connection reuse, DSN rewriting, credential logging, or session changes.
 * Calls from dynamically loaded extensions or inside libpq itself are not
 * necessarily intercepted. Do not treat counters as a complete process trace.
 */
#include <libpq-fe.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int enabled;
static atomic_ulong sync_calls, params_calls, start_calls, start_params_calls;
static atomic_ulong finish_calls, reset_calls, notice_processor_calls, notice_receiver_calls;
static void summary(void) {
    fprintf(stderr,
        "PHRUNNER_LIBPQ_TRACE sync=%lu params=%lu start=%lu start_params=%lu finish=%lu reset=%lu notice_processor=%lu notice_receiver=%lu\n",
        atomic_load(&sync_calls),atomic_load(&params_calls),atomic_load(&start_calls),
        atomic_load(&start_params_calls),atomic_load(&finish_calls),atomic_load(&reset_calls),
        atomic_load(&notice_processor_calls),atomic_load(&notice_receiver_calls));
}
__attribute__((constructor)) static void init_trace(void) {
    const char *flag=getenv("PHRUNNER_LIBPQ_TRACE");
    enabled=flag && strcmp(flag,"1")==0;
    if(enabled) atexit(summary);
}
#define COUNT(x) do { if(enabled) atomic_fetch_add_explicit(&(x),1,memory_order_relaxed); } while(0)

PGconn *__real_PQconnectdb(const char *);
PGconn *__wrap_PQconnectdb(const char *info) {
    COUNT(sync_calls); return __real_PQconnectdb(info);
}
PGconn *__real_PQconnectdbParams(const char *const *,const char *const *,int);
PGconn *__wrap_PQconnectdbParams(const char *const *keys,const char *const *values,int expand) {
    COUNT(params_calls); return __real_PQconnectdbParams(keys,values,expand);
}
PGconn *__real_PQconnectStart(const char *);
PGconn *__wrap_PQconnectStart(const char *info) {
    COUNT(start_calls); return __real_PQconnectStart(info);
}
PGconn *__real_PQconnectStartParams(const char *const *,const char *const *,int);
PGconn *__wrap_PQconnectStartParams(const char *const *keys,const char *const *values,int expand) {
    COUNT(start_params_calls); return __real_PQconnectStartParams(keys,values,expand);
}
void __real_PQfinish(PGconn *);
void __wrap_PQfinish(PGconn *conn) {
    COUNT(finish_calls); __real_PQfinish(conn);
}
void __real_PQreset(PGconn *);
void __wrap_PQreset(PGconn *conn) {
    COUNT(reset_calls); __real_PQreset(conn);
}
PQnoticeProcessor __real_PQsetNoticeProcessor(PGconn *,PQnoticeProcessor,void *);
PQnoticeProcessor __wrap_PQsetNoticeProcessor(PGconn *conn,PQnoticeProcessor cb,void *arg) {
    COUNT(notice_processor_calls); return __real_PQsetNoticeProcessor(conn,cb,arg);
}
PQnoticeReceiver __real_PQsetNoticeReceiver(PGconn *,PQnoticeReceiver,void *);
PQnoticeReceiver __wrap_PQsetNoticeReceiver(PGconn *conn,PQnoticeReceiver cb,void *arg) {
    COUNT(notice_receiver_calls); return __real_PQsetNoticeReceiver(conn,cb,arg);
}
