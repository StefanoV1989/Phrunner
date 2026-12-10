//! PHP-independent experimental dispatcher. No PHP headers, Zend or build.rs.
#[allow(dead_code)]
#[path = "../../src/handoff.rs"]
mod handoff;
mod supervisor;
mod acme_http01;
mod acme_client;
mod acme_policy;
mod tls_failover;
mod tls_notifications;
mod http_ingress;
mod php_ini_migration;
#[path="../../src/ini_portable.rs"]
mod ini_portable;
mod cgroup;
mod observer;
#[allow(dead_code)]
#[path="../../src/routing.rs"]
mod routing;
#[allow(dead_code)]
#[path="../../src/sakerfile.rs"]
mod sakerfile;
#[allow(dead_code)]
#[path="../../src/http_cache.rs"]
mod http_cache;
mod sakerfile_state;
use std::net::SocketAddr;
fn main()->Result<(),Box<dyn std::error::Error>>{
    let args:Vec<String>=std::env::args().collect();
    if args.get(1).map(String::as_str)==Some("tls-challenge-serve"){
        return acme_http01::run(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("tls-notify"){
        return supervisor::notify_tls(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("tls-failover-all"){
        return supervisor::failover_all_tls(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("tls-failover"){
        return supervisor::failover_tls(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("tls-renew-all"){
        return supervisor::renew_all_tls(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("tls-issue"){
        return supervisor::issue_tls(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("tls-reconcile"){
        return supervisor::reconcile_tls(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("tls-rotate"){
        return supervisor::rotate_tls(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("runtime-list"){
        return supervisor::list_runtimes(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("runtime-install"){
        return supervisor::install_runtime_package(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("runtime-package-check"){
        return supervisor::check_runtime_package(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("php-config-approve"){
        return supervisor::approve_php_revision(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("php-config-stage"){
        return supervisor::stage_php_revision(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("php-config-capture"){
        return php_ini_migration::capture_run(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("php-config-plan"){
        return php_ini_migration::run(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("extension-install"){
        return supervisor::install_extension_package(&args[2..])
    }
    if args.get(1).map(String::as_str)==Some("extension-import"){
        return supervisor::import_extension(&args[2..])
    }
    if args.len()==3&&args[1]=="--config"{
        return supervisor::serve(std::path::Path::new(&args[2]))
    }
    if args.len()<4||args[1]!="handoff-dispatch"{
        return Err("usage: phrunner-master --config PATH | handoff-dispatch LOOPBACK:PORT HOST=FD ...".into())
    }
    let listen=args[2].parse::<SocketAddr>()?;
    let routes=handoff::routes(&args[3..])?;
    tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build()?.block_on(handoff::dispatch(listen,routes))?;
    Ok(())
}
