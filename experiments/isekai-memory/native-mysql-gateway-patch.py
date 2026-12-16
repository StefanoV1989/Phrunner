#!/usr/bin/env python3
"""Integrate existing generic native mysqlnd transport into disposable HTTP probe.
The application adapter is unchanged. Scoped default schema is CI-only.
"""
import pathlib,shutil,sys
repo,probe=map(pathlib.Path,sys.argv[1:])
root=probe/'http'
def replace(p,old,new):
    s=p.read_text()
    assert s.count(old)==1,(p,old)
    p.write_text(s.replace(old,new))
for name in ('mysql_wire.rs','mysql_direct.rs','mysql_framing.rs','db_profiles.rs'):
    shutil.copyfile(repo/'src'/name,root/'src'/name)
shutil.copyfile(repo/'native/mysqlnd_bridge.c',root/'mysqlnd_bridge.c')
p=root/'src/mysql_wire.rs'
replace(p,'if user.is_null()||password.is_null()||db.is_null()||user_len>64||password_len>1024||db_len>64{','if user.is_null()||password.is_null()||(db.is_null()&&db_len!=0)||user_len>64||password_len>1024||db_len>64{')
replace(p,'let d=unsafe{std::slice::from_raw_parts(db,db_len)};','let d=if db_len==0{&[][..]}else{unsafe{std::slice::from_raw_parts(db,db_len)}};')
replace(p,'let valid=pool.settings.user.as_slice().ct_eq(u)&pool.settings.password.as_slice().ct_eq(p)&pool.settings.db.as_slice().ct_eq(d);','''let scoped=d.is_empty()&&std::env::var("PHRUNNER_PROXY_SCOPED_DEFAULT_SCHEMA").as_deref()==Ok("1");
        let valid=pool.settings.user.as_slice().ct_eq(u)&pool.settings.password.as_slice().ct_eq(p)&(pool.settings.db.as_slice().ct_eq(d)|subtle::Choice::from(scoped as u8));''')
p=root/'mysqlnd_bridge.c'
replace(p,'    if(!profile)\n        return original_conn->connect_handshake(conn,scheme,username,password,database,flags);','''    if(!profile){
        fprintf(stderr,"MYSQL_NATIVE_DIAG unmatched_endpoint\\n");
        return original_conn->connect_handshake(conn,scheme,username,password,database,flags);
    }
    static _Thread_local unsigned diag_count;
    if(diag_count<8){++diag_count;fprintf(stderr,"MYSQL_NATIVE_DIAG profile_selected schema_empty=%d\\n",database->l==0);}''')
replace(p,'        SET_CLIENT_ERROR(conn->error_info,CR_CONNECTION_ERROR,UNKNOWN_SQLSTATE,"Unsupported native MySQL handshake options");','''        fprintf(stderr,"MYSQL_NATIVE_DIAG unsupported_options persistent=%d charset=%u flags_unsupported=%u\\n",conn->persistent,charset?charset->nr:0,flags & ~allowed);
        SET_CLIENT_ERROR(conn->error_info,CR_CONNECTION_ERROR,UNKNOWN_SQLSTATE,"Unsupported native MySQL handshake options");''')
replace(p,'    if(!h){\n        if(err==1045)', '''    if(!h){
        fprintf(stderr,"MYSQL_NATIVE_DIAG lease_error=%d\\n",err);
        if(err==1045)''')
# mysqli_init() allocates mysqlnd with persistent allocator even for
# noncached connections. Permit that allocator only in this CI variant
# with mysqli's persistent connection cache explicitly disabled.
replace(p,'    if(conn->persistent || !charset || charset->nr!=45 ||','''    bool scoped_allocator=getenv("PHRUNNER_NATIVE_CI_MYSQLI_ALLOCATOR") &&
        !strcmp(getenv("PHRUNNER_NATIVE_CI_MYSQLI_ALLOCATOR"),"1") &&
        zend_ini_long("mysqli.allow_persistent",sizeof("mysqli.allow_persistent")-1,0)==0;
    if((conn->persistent && !scoped_allocator) || !charset || charset->nr!=45 ||''')
replace(p,'static int installed;','''static int installed;
static _Thread_local unsigned active_leases;
unsigned pr_mysqlnd_ci_active_leases(void){return active_leases;}''')
replace(p,'    pr_mysql_native_close(h);return 0;','''    if(!active_leases)abort();
    --active_leases;
    pr_mysql_native_close(h);return 0;''')
replace(p,'    return s;\n}\nstatic php_stream *native_open','''    ++active_leases;
    return s;
}
static php_stream *native_open''')
p=root/'Cargo.toml'
replace(p,'"time", "sync", "signal"','"time", "sync", "signal", "io-util", "macros"')
replace(p,'[build-dependencies]','''sha2 = "0.10"
sha1 = "0.10"
rsa = { version = "0.9", features = ["pem"] }
subtle = "2.6"
getrandom = "0.2"

[build-dependencies]''')
p=root/'build.rs'
replace(p,'    cc.file("../http.c")','    cc.file("mysqlnd_bridge.c");\n    cc.file("../http.c")')
p=root/'src/main.rs'
replace(p,'fn main(){','mod mysql_wire;\nmod db_profiles;\nfn main(){')
replace(p,'    assert_eq!(unsafe{tensei_global_init(ini.as_ptr())},1);','    mysql_wire::start_native_from_env().expect("native MySQL startup");\n    assert_eq!(unsafe{tensei_global_init(ini.as_ptr())},1);')
replace(p,'    unsafe{tensei_global_end()};println!','    unsafe{tensei_global_end()};mysql_wire::stop_native();println!')
p=probe/'http.c'
replace(p,'static char *embed_argv[]','extern void pr_mysqlnd_install(void);\nstatic char *embed_argv[]')
replace(p,'    if(php_embed_init(1,embed_argv)!=SUCCESS)return 0;','    if(php_embed_init(1,embed_argv)!=SUCCESS)return 0;\n    pr_mysqlnd_install();')

p=probe/'probe.c'
replace(p,'static void seal(arena *a,int id){','''extern unsigned pr_mysqlnd_ci_active_leases(void);
static void seal(arena *a,int id){
    CHECK(pr_mysqlnd_ci_active_leases()==0,"no native lease at seal");''')
replace(p,'static void restore_world(int id){','''static void restore_world(int id){
    CHECK(pr_mysqlnd_ci_active_leases()==0,"no native lease at rollback");''')
