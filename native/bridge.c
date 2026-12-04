#include "bridge.h"
#include <php.h>
#include <SAPI.h>
#include <php_main.h>
#include <php_variables.h>
#include <sapi/embed/php_embed.h>
#include <Zend/zend_signal.h>
#include <TSRM/TSRM.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <signal.h>
#include <time.h>

#ifndef ZTS
#error PHrunner requires PHP ZTS
#endif

#define MAX_BODY (16u * 1024u * 1024u)
#define MAX_HEADERS (64u * 1024u)
typedef struct {
    const pr_request *request;
    pr_response *response;
    size_t offset;
    int allow_stream, streaming;
} pr_context;
extern int pr_stream_start(void *, int, const uint8_t *, size_t);
extern int pr_stream_write(void *, const uint8_t *, size_t);

static pr_context *ctx(void) { return (pr_context *) SG(server_context); }
static int append(uint8_t **data, size_t *len, size_t *cap, const void *src, size_t n, size_t limit) {
    if (n > limit - *len) return 0;
    if (*len + n > *cap) {
        size_t next = *cap ? *cap : 4096;
        while (next < *len+n) next *= 2;
        uint8_t *p = realloc(*data, next);
        if (!p) return 0;
        *data=p; *cap=next;
    }
    if (n) memcpy(*data+*len, src, n);
    *len += n;
    return 1;
}
static size_t pr_write(const char *buf, size_t len) {
    pr_context *c=ctx();
    if (!c) return len;
    pr_response *r=c->response;
    if (r->failed) return len;
    if (c->streaming) {
        if (!pr_stream_write(c->request->stream,(const uint8_t *)buf,len)) r->failed=1;
    } else if (!append(&r->body,&r->body_len,&r->body_cap,buf,len,MAX_BODY)) r->failed=1;
    return len;
}
static void pr_flush(void *unused) {
    (void)unused;
    pr_context *c=ctx();
    if (!c || !c->allow_stream || c->streaming || c->response->failed || !c->request->stream) return;
    int status=SG(sapi_headers).http_response_code;
    if (!strcmp(c->request->method,"HEAD") || status<200 || status==204 || status==205 || status==304) return;
    /* PHP's normal output buffering is still authoritative; only bytes
       already delivered to ub_write are available here. */
    if (sapi_send_headers()==FAILURE || c->response->failed) {c->response->failed=1;return;}
    pr_response *r=c->response;
    if (!pr_stream_start(c->request->stream,r->status,r->headers,r->headers_len)) {r->failed=1;return;}
    c->streaming=1;
    if (r->body_len && !pr_stream_write(c->request->stream,r->body,r->body_len)) r->failed=1;
    free(r->body);r->body=NULL;r->body_len=0;r->body_cap=0;
}
static size_t pr_read_post(char *buf, size_t max) {
    pr_context *c=ctx();
    if (!c) return 0;
    size_t remain=c->request->body_len-c->offset;
    if (max>remain) max=remain;
    if (max) memcpy(buf,c->request->body+c->offset,max);
    c->offset+=max;
    return max;
}
static char *pr_cookies(void) {
    pr_context *c=ctx();
    return c ? (char *)c->request->cookie : NULL;
}
static void pr_variables(zval *arr) {
    pr_context *c=ctx();
    php_import_environment_variables(arr);
    /* Never inherit HTTP authentication from process environment. */
    zend_hash_str_del(Z_ARRVAL_P(arr),"HTTP_AUTHORIZATION",sizeof("HTTP_AUTHORIZATION")-1);
    zend_hash_str_del(Z_ARRVAL_P(arr),"PHP_AUTH_USER",sizeof("PHP_AUTH_USER")-1);
    zend_hash_str_del(Z_ARRVAL_P(arr),"PHP_AUTH_PW",sizeof("PHP_AUTH_PW")-1);
    zend_hash_str_del(Z_ARRVAL_P(arr),"PHP_AUTH_DIGEST",sizeof("PHP_AUTH_DIGEST")-1);
    if (!c) return;
    for (size_t i=0; i<c->request->vars_len; i++) {
        const pr_var *v=&c->request->vars[i];
        php_register_variable_safe(v->name,v->value,strlen(v->value),arr);
    }
    /* Authentication is parsed by PHP, not by the Rust HTTP layer. */
    if (SG(request_info).auth_user) php_register_variable_safe("PHP_AUTH_USER",SG(request_info).auth_user,strlen(SG(request_info).auth_user),arr);
    if (SG(request_info).auth_password) php_register_variable_safe("PHP_AUTH_PW",SG(request_info).auth_password,strlen(SG(request_info).auth_password),arr);
    if (SG(request_info).auth_digest) php_register_variable_safe("PHP_AUTH_DIGEST",SG(request_info).auth_digest,strlen(SG(request_info).auth_digest),arr);
}
static int pr_headers(sapi_headers_struct *headers) {
    pr_context *c=ctx();
    if (!c) return SAPI_HEADER_SENT_SUCCESSFULLY;
    pr_response *r=c->response;
    r->status=headers->http_response_code;
    zend_llist_position pos;
    sapi_header_struct *h;
    for (h=zend_llist_get_first_ex(&headers->headers,&pos); h; h=zend_llist_get_next_ex(&headers->headers,&pos)) {
        if (!append(&r->headers,&r->headers_len,&r->headers_cap,h->header,h->header_len,MAX_HEADERS) ||
            !append(&r->headers,&r->headers_len,&r->headers_cap,"\n",1,MAX_HEADERS)) r->failed=1;
    }
    return SAPI_HEADER_SENT_SUCCESSFULLY;
}
static void pr_log(const char *message, int type) {
    (void)type;
    fprintf(stderr,"PHP: %s\n",message);
}
extern void pr_mysqlnd_install(void);
extern void pr_mysqlnd_uninstall(void);
int pr_init(const char *ini, const char *binary) {
    signal(SIGPIPE,SIG_IGN);
    php_tsrm_startup();
    zend_signal_startup();
    php_embed_module.name="phrunner";
    php_embed_module.pretty_name="PHrunner embedded PHP";
    php_embed_module.ub_write=pr_write;
    php_embed_module.flush=pr_flush;
    php_embed_module.read_post=pr_read_post;
    php_embed_module.read_cookies=pr_cookies;
    php_embed_module.register_server_variables=pr_variables;
    php_embed_module.send_headers=pr_headers;
    php_embed_module.log_message=pr_log;
    php_embed_module.php_ini_path_override=(char *)ini;
    php_embed_module.executable_location=(char *)binary;
    php_embed_module.php_ini_ignore_cwd=1;
    sapi_startup(&php_embed_module);
    if (php_embed_module.startup(&php_embed_module)!=SUCCESS) return -1;
    pr_mysqlnd_install();
    return 0;
}
void pr_shutdown(void) {
    pr_mysqlnd_uninstall();
    php_module_shutdown();
    sapi_shutdown();
    tsrm_shutdown();
}
void pr_thread_init(void) { (void)ts_resource(0); }
void pr_thread_shutdown(void) { ts_free_thread(); }
/* CLOCK_MONOTONIC, only on explicitly sampled requests. Never log
   application content, credentials or request identifiers. */
static uint64_t pr_now_ns(void) {
    struct timespec ts;
    if(clock_gettime(CLOCK_MONOTONIC,&ts)!=0) return 0;
    return (uint64_t)ts.tv_sec*1000000000ull+(uint64_t)ts.tv_nsec;
}
static uint64_t pr_elapsed(uint64_t start,uint64_t end) {
    return start && end>=start ? end-start : 0;
}
int pr_execute(const pr_request *req, pr_response *res) {
    pr_context context={req,res,0,0,0};
    volatile int started=0, failed=0;
    memset(res,0,sizeof(*res)); res->status=200;
    SG(server_context)=&context;
    SG(options)|=SAPI_OPTION_NO_CHDIR;
    SG(request_info).request_method=req->method;
    SG(request_info).request_uri=(char *)req->uri;
    SG(request_info).query_string=(char *)req->query;
    SG(request_info).path_translated=(char *)req->script;
    SG(request_info).content_type=req->content_type;
    SG(request_info).content_length=(zend_long)req->body_len;
    SG(request_info).proto_num=req->proto_num;
    SG(request_info).no_headers=0;
    SG(request_info).headers_only=0;
    SG(request_info).argc=0; SG(request_info).argv=NULL;
    SG(sapi_headers).http_response_code=200;
    volatile uint64_t startup_begin=req->profile?pr_now_ns():0, execute_begin=0;
    zend_first_try {
        if (req->authorization && req->authorization[0]) php_handle_auth_data(req->authorization);
        if (php_request_startup()==SUCCESS) {
            started=1;
            if(req->profile){execute_begin=pr_now_ns();res->startup_ns=pr_elapsed(startup_begin,execute_begin);}
            zend_file_handle file;
            zend_stream_init_filename(&file,req->script);
            context.allow_stream=1;
            if (!php_execute_script(&file) && EG(exit_status)!=0) failed=1;
            context.allow_stream=0;
            zend_destroy_file_handle(&file);
        } else { failed=1; }
    } zend_catch { if (!started || EG(exit_status)!=0) failed=1; } zend_end_try();
    context.allow_stream=0;
    if (!started) {
        /* A failed startup may leave a partially initialized Zend context.
           Do not reuse it. Supervisor must restart the process. */
        fprintf(stderr,"PHrunner: PHP request startup failed\n");
        abort();
    }
    uint64_t shutdown_begin=req->profile?pr_now_ns():0;
    if(req->profile)res->execute_ns=pr_elapsed(execute_begin,shutdown_begin);
    zend_first_try {
        php_request_shutdown(NULL);
    } zend_catch {
        fprintf(stderr,"PHrunner: PHP request shutdown failed\n");
        abort();
    } zend_end_try();
    if(req->profile)res->shutdown_ns=pr_elapsed(shutdown_begin,pr_now_ns());
    SG(server_context)=NULL;
    SG(request_info).request_method=NULL;
    SG(request_info).request_uri=NULL;
    SG(request_info).query_string=NULL;
    SG(request_info).path_translated=NULL;
    SG(request_info).content_type=NULL;
    SG(request_info).cookie_data=NULL;
    if (failed && context.streaming) res->failed=1;
    if (failed && res->status<400) res->status=500;
    return res->failed ? -1 : 0;
}
void pr_free(pr_response *res) {
    free(res->body); free(res->headers);
    memset(res,0,sizeof(*res));
}
