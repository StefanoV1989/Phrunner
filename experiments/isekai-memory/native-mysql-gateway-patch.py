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
# Shared bridge now owns the scoped allocator, null-schema authentication,
# and thread-local live-lease accounting. Keep the legacy CI driver flag
# mapping below, but do not patch authentication or allocator checks twice.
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
replace(p,'    assert_eq!(unsafe{tensei_global_init(ini.as_ptr())},1);','    if std::env::var("PHRUNNER_NATIVE_CI_MYSQLI_ALLOCATOR").as_deref()==Ok("1") && std::env::var("PHRUNNER_PROXY_SCOPED_DEFAULT_SCHEMA").as_deref()==Ok("1"){std::env::set_var("PHRUNNER_NATIVE_MYSQLI_SCOPED","1");}\n    mysql_wire::start_native_from_env().expect("native MySQL startup");\n    assert_eq!(unsafe{tensei_global_init(ini.as_ptr())},1);')
replace(p,'    unsafe{tensei_global_end()};println!','    unsafe{tensei_global_end()};mysql_wire::stop_native();println!')
p=probe/'http.c'
replace(p,'static char *embed_argv[]','extern void pr_mysqlnd_install(void);\nstatic char *embed_argv[]')
replace(p,'    if(php_embed_init(1,embed_argv)!=SUCCESS)return 0;','    if(php_embed_init(1,embed_argv)!=SUCCESS)return 0;\n    pr_mysqlnd_install();')

p=probe/'probe.c'
replace(p,'static void seal(arena *a,int id){','''extern unsigned pr_mysqlnd_active_leases(void);
static void seal(arena *a,int id){
    CHECK(pr_mysqlnd_active_leases()==0,"no native lease at seal");''')
replace(p,'static void restore_world(int id){','''static void restore_world(int id){
    CHECK(pr_mysqlnd_active_leases()==0,"no native lease at rollback");''')
