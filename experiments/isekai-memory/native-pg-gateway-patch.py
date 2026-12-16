#!/usr/bin/env python3
"""Use the existing production libpq wrapper/pool in the isolated CI gateway."""
import pathlib,shutil,sys
repo,probe=map(pathlib.Path,sys.argv[1:])
root=probe/'http'
def replace(p,old,new):
    s=p.read_text();assert s.count(old)==1,(p,old);p.write_text(s.replace(old,new))
for name in ('libpq_pool.rs','db_profiles.rs'):
    shutil.copyfile(repo/'src'/name,root/'src'/name)
p=root/'src/libpq_pool.rs';p.write_text(p.read_text().replace('phrunner::db_profiles::','crate::db_profiles::'))
shutil.copyfile(repo/'native/libpq_probe.c',root/'libpq_probe.c')
p=root/'libpq_probe.c'
replace(p,'static int enabled;','static int enabled;\nstatic _Thread_local unsigned active_leases;\nunsigned pr_pg_ci_active_leases(void){return active_leases;}')
replace(p,'            pr_pg_new_done(id,(uintptr_t)conn);return conn;','            pr_pg_new_done(id,(uintptr_t)conn);++active_leases;return conn;')
replace(p,'            pr_pg_reused(id);return conn;','            pr_pg_reused(id);++active_leases;return conn;')
replace(p,'    if(!owned){__real_PQfinish(conn);return;}','    if(!owned){__real_PQfinish(conn);return;}\n    if(!active_leases)abort();--active_leases;')
p=root/'build.rs'
replace(p,'    cc.file("../http.c")','''    let pg=Command::new("pg_config").arg("--includedir").output().expect("pg_config");
    assert!(pg.status.success());
    cc.include(String::from_utf8(pg.stdout).unwrap().trim());
    cc.file("libpq_probe.c");
    for symbol in ["PQconnectdb","PQconnectdbParams","PQconnectStart","PQconnectStartParams","PQfinish","PQreset","PQresetStart","PQtrace","PQsetNoticeProcessor","PQsetNoticeReceiver"] {
        println!("cargo:rustc-link-arg=-Wl,--wrap={symbol}");
    }
    cc.file("../http.c")''')
p=root/'src/main.rs'
replace(p,'fn main(){','mod libpq_pool;\nmod db_profiles;\nextern "C"{fn pr_pg_pool_init()->i32;}\nfn main(){')
replace(p,'    assert_eq!(unsafe{tensei_global_init(ini.as_ptr())},1);','    assert_eq!(unsafe{pr_pg_pool_init()},1);\n    libpq_pool::start_reaper().expect("libpq reaper");\n    assert_eq!(unsafe{tensei_global_init(ini.as_ptr())},1);')
replace(p,'    unsafe{tensei_global_end()};println!','    unsafe{tensei_global_end()};libpq_pool::shutdown();println!')
p=probe/'probe.c'
replace(p,'static void seal(arena *a,int id){','''extern unsigned pr_pg_ci_active_leases(void);
static void seal(arena *a,int id){
    CHECK(pr_pg_ci_active_leases()==0,"no PG lease at seal");''')
replace(p,'static void restore_world(int id){','''static void restore_world(int id){
    CHECK(pr_pg_ci_active_leases()==0,"no PG lease at rollback");''')
