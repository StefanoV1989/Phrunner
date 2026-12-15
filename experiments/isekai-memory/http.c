/* CI-only same-process Symfony HTTP proof. No Zend pointer escapes. */
#define main isekai_synthetic_main
#include "probe.c"
#undef main
typedef struct {const unsigned char *ptr;size_t len;} span;
typedef struct {span name,value;} http_header;
typedef struct {
    unsigned char *body,*headers;
    size_t body_cap,header_cap,body_len,header_len;
    int status;
} http_reply;
static _Thread_local uint64_t http_requests,http_dispatch,http_reset;
static char *embed_argv[]={"tensei-http",NULL};
int tensei_global_init(const char *ini){
    CHECK(getenv("GITHUB_ACTIONS")&&!strcmp(getenv("GITHUB_ACTIONS"),"true"),"CI only");
    php_embed_module.php_ini_ignore_cwd=1;
    php_embed_module.php_ini_path_override=(char*)ini;
    return php_embed_init(1,embed_argv)==SUCCESS;
}
void tensei_global_end(void){php_embed_shutdown();}
int tensei_owner_init(void){
    (void)ts_resource(0);
    SG(options)|=SAPI_OPTION_NO_CHDIR;
    CHECK(php_request_startup()==SUCCESS,"HTTP owner root startup");
    create_with_boot(0,"require getenv('TENSEI_BOOTSTRAP');","tensei_http_dispatch");
    http_requests=http_dispatch=http_reset=0;
    return 1;
}
static void span_string(zval *z,span s){ZVAL_STRINGL(z,(const char*)s.ptr,s.len);}
int tensei_http_request(span method,span uri,span body,const http_header *headers,size_t n,http_reply *out){
    arena *a=&worlds[0];
    CHECK(saker_tsrm_probe_select(0),"HTTP select");
    CHECK(zend_mm_get_heap()==a->heap&&SG(server_context)==&a->marker,"HTTP world identity");
    bool trace=http_requests<4||(uri.len>=11&&!memcmp(uri.ptr,"/__sandbox/",11));
    if(trace)fprintf(stderr,"TENSEI_HTTP_DISPATCH_BEGIN thread=%lu seq=%llu uri=%.*s map_last=%zu map_size=%zu\n",(unsigned long)pthread_self(),(unsigned long long)http_requests,(int)uri.len,uri.ptr,CG(map_ptr_last),CG(map_ptr_size));
    uint64_t start=ns();
    zval params[4],retval;
    span_string(&params[0],method);span_string(&params[1],uri);span_string(&params[2],body);
    array_init_size(&params[3],n);
    for(size_t i=0;i<n;i++){
        zval pair,name,value;
        array_init_size(&pair,2);span_string(&name,headers[i].name);span_string(&value,headers[i].value);
        add_next_index_zval(&pair,&name);add_next_index_zval(&pair,&value);
        add_next_index_zval(&params[3],&pair);
    }
    ZVAL_UNDEF(&retval);volatile int ok=0;
    zend_first_try{
        ok=call_user_function(EG(function_table),NULL,&a->callable,&retval,4,params)==SUCCESS&&!EG(exception)&&Z_TYPE(retval)==IS_ARRAY;
    }zend_catch{ok=0;}zend_end_try();
    if(!ok&&EG(exception)){
        zend_object *ex=EG(exception);zval rv;
        zval *msg=zend_read_property(ex->ce,ex,"message",sizeof("message")-1,1,&rv);
        fprintf(stderr,"TENSEI_HTTP_EXCEPTION class=%s message=%s\n",ZSTR_VAL(ex->ce->name),msg&&Z_TYPE_P(msg)==IS_STRING?Z_STRVAL_P(msg):"unknown");
    }
    CHECK(ok,"HTTP dispatch");
    if(trace)fprintf(stderr,"TENSEI_HTTP_DISPATCH_OK thread=%lu seq=%llu\n",(unsigned long)pthread_self(),(unsigned long long)http_requests);
    zval *status=zend_hash_index_find(Z_ARRVAL(retval),0),*h=zend_hash_index_find(Z_ARRVAL(retval),1),*b=zend_hash_index_find(Z_ARRVAL(retval),2);
    CHECK(status&&Z_TYPE_P(status)==IS_LONG&&Z_LVAL_P(status)>=100&&Z_LVAL_P(status)<=599&&h&&Z_TYPE_P(h)==IS_ARRAY&&b&&Z_TYPE_P(b)==IS_STRING,"response shape");
    CHECK(Z_STRLEN_P(b)<=out->body_cap,"response body bound");
    out->status=(int)Z_LVAL_P(status);out->body_len=Z_STRLEN_P(b);out->header_len=0;
    memcpy(out->body,Z_STRVAL_P(b),out->body_len);
    zval *pair;
    ZEND_HASH_FOREACH_VAL(Z_ARRVAL_P(h),pair){
        CHECK(Z_TYPE_P(pair)==IS_ARRAY,"response header pair");
        zval *k=zend_hash_index_find(Z_ARRVAL_P(pair),0),*v=zend_hash_index_find(Z_ARRVAL_P(pair),1);
        CHECK(k&&v&&Z_TYPE_P(k)==IS_STRING&&Z_TYPE_P(v)==IS_STRING,"response header strings");
        size_t kl=Z_STRLEN_P(k),vl=Z_STRLEN_P(v);
        CHECK(kl<=65535&&vl<=65535&&4+kl+vl<=out->header_cap-out->header_len,"response headers bound");
        unsigned char *p=out->headers+out->header_len;
        p[0]=(unsigned char)(kl>>8);p[1]=(unsigned char)kl;p[2]=(unsigned char)(vl>>8);p[3]=(unsigned char)vl;
        memcpy(p+4,Z_STRVAL_P(k),kl);memcpy(p+4+kl,Z_STRVAL_P(v),vl);out->header_len+=4+kl+vl;
    }ZEND_HASH_FOREACH_END();
    zval_ptr_dtor(&retval);
    for(int i=0;i<4;i++)zval_ptr_dtor(&params[i]);
    http_dispatch+=ns()-start;
    start=ns();restore_world(0);http_reset+=ns()-start;++http_requests;
    if(trace)fprintf(stderr,"TENSEI_HTTP_RESTORE_OK thread=%lu seq=%llu\n",(unsigned long)pthread_self(),(unsigned long long)http_requests-1);
    CHECK(saker_tsrm_probe_select(-1),"HTTP root after reincarnation");
    return 1;
}
void tensei_owner_end(void){
    fprintf(stderr,"TENSEI_HTTP_OWNER_DRAINED requests=%llu dispatch_mean_us=%.3f reset_mean_us=%.3f\n",(unsigned long long)http_requests,http_requests?(double)http_dispatch/http_requests/1000:0,http_requests?(double)http_reset/http_requests/1000:0);
    destroy_worlds(1);php_request_shutdown(NULL);SG(server_context)=NULL;ts_free_thread();
}
