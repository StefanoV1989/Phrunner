#define _GNU_SOURCE
#include <php.h>
#include <main/php_streams.h>
#include <ext/mysqlnd/mysqlnd.h>
#include <ext/mysqlnd/mysqlnd_ext_plugin.h>
#include <ext/mysqlnd/mysqlnd_structs.h>
#include <ext/mysqlnd/mysqlnd_priv.h>
#include <stdint.h>
#include <sys/types.h>

extern int pr_mysql_native_enabled(void);
extern int pr_mysql_native_matches(const uint8_t *,size_t);
extern void *pr_mysql_native_open(void);
extern ssize_t pr_mysql_native_read(void *,uint8_t *,size_t);
extern ssize_t pr_mysql_native_write(void *,const uint8_t *,size_t);
extern void pr_mysql_native_close(void *);

static MYSQLND_CLASS_METHODS_TYPE(mysqlnd_vio) original;
static int installed;

static ssize_t native_write(php_stream *s,const char *p,size_t n) {
    return pr_mysql_native_write(s->abstract,(const uint8_t *)p,n);
}
static ssize_t native_read(php_stream *s,char *p,size_t n) {
    ssize_t k=pr_mysql_native_read(s->abstract,(uint8_t *)p,n);
    if(k<=0) s->eof=1;
    return k;
}
static int native_close(php_stream *s,int close_handle) {
    (void)close_handle;
    void *h=s->abstract;s->abstract=NULL;
    pr_mysql_native_close(h);return 0;
}
static int native_flush(php_stream *s){(void)s;return 0;}
static const php_stream_ops native_ops={
    native_write,native_read,native_close,native_flush,
    "PHrunner native MySQL",NULL,NULL,NULL,NULL
};
static php_stream *native_open(MYSQLND_VIO * const vio,const MYSQLND_CSTRING scheme,
    const bool persistent,MYSQLND_STATS * const stats,MYSQLND_ERROR_INFO * const err)
{
    if(!pr_mysql_native_matches((const uint8_t *)scheme.s,scheme.l))
        return original.open_tcp_or_unix(vio,scheme,persistent,stats,err);
    /* No native persistent mysqlnd/PDO object, SSL downgrade, or silent
       fallback for the intercepted address. Other endpoints are unchanged. */
    if(persistent || vio->data->options.ssl_key || vio->data->options.ssl_cert ||
       vio->data->options.ssl_ca || vio->data->options.ssl_capath ||
       vio->data->options.ssl_cipher || vio->data->options.ssl_verify_peer != MYSQLND_SSL_PEER_DEFAULT) {
        SET_CLIENT_ERROR(err,CR_CONNECTION_ERROR,UNKNOWN_SQLSTATE,"Unsupported native MySQL transport options");
        return NULL;
    }
    void *h=pr_mysql_native_open();
    if(!h){SET_CLIENT_ERROR(err,CR_CONNECTION_ERROR,UNKNOWN_SQLSTATE,"Native MySQL admission failed");return NULL;}
    php_stream *s=php_stream_alloc(&native_ops,h,NULL,"r+");
    if(!s){pr_mysql_native_close(h);return NULL;}
    /* Same resource-list ownership transfer used by mysqlnd's normal
       nonpersistent stream path: VIO owns it until close_stream. */
    if(s->res){
        dtor_func_t old=EG(regular_list).pDestructor;
        EG(regular_list).pDestructor=NULL;
        zend_hash_index_del(&EG(regular_list),s->res->handle);
        EG(regular_list).pDestructor=old;
        efree(s->res);s->res=NULL;
    }
    s->flags|=PHP_STREAM_FLAG_NO_SEEK|PHP_STREAM_FLAG_NO_BUFFER|PHP_STREAM_FLAG_SUPPRESS_ERRORS;
    return s;
}
static void native_post_connect(MYSQLND_VIO * const vio,const MYSQLND_CSTRING scheme,
    MYSQLND_STATS * const stats,MYSQLND_ERROR_INFO * const err)
{
    php_stream *s=vio->data->m.get_stream(vio);
    /* Stock TCP option handler casts stream->abstract to php_netstream_data_t.
       The custom stream stores an opaque Rust handle, never make that cast. */
    if(s && s->ops==&native_ops) return;
    original.post_connect_set_opt(vio,scheme,stats,err);
}
static enum_func_status native_enable_ssl(MYSQLND_VIO * const vio) {
    php_stream *s=vio->data->m.get_stream(vio);
    if(s && s->ops==&native_ops)return FAIL;
    return original.enable_ssl(vio);
}
void pr_mysqlnd_install(void) {
    if(!pr_mysql_native_enabled()||installed)return;
    original=*mysqlnd_vio_get_methods();
    MYSQLND_CLASS_METHODS_TYPE(mysqlnd_vio) methods=original;
    methods.open_tcp_or_unix=native_open;
    methods.post_connect_set_opt=native_post_connect;
    methods.enable_ssl=native_enable_ssl;
    mysqlnd_vio_set_methods(&methods);
    installed=1;
}
void pr_mysqlnd_uninstall(void) {
    if(installed){mysqlnd_vio_set_methods(&original);installed=0;}
}
