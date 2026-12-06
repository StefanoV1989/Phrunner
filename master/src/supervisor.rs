//! Trusted loopback-only prototype supervisor. Same UID, no hot reload yet.
use crate::handoff;
use serde::Deserialize;
use std::{collections::HashMap,io,net::SocketAddr,os::{fd::AsRawFd,unix::{net::UnixDatagram,process::CommandExt}},path::{Path,PathBuf},process::{Child,Command},sync::Arc,time::{Duration,Instant}};
type Result<T>=std::result::Result<T,Box<dyn std::error::Error>>;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Config{listen:SocketAddr,sites:Vec<Site>}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Site{hosts:Vec<String>,runtime:PathBuf,config:PathBuf,#[serde(default)] env:HashMap<String,String>}
struct Children(Vec<Child>);
impl Drop for Children{
    fn drop(&mut self){
        for child in &mut self.0{
            if matches!(child.try_wait(),Ok(None)){unsafe{libc::kill(child.id() as i32,libc::SIGTERM);}}
        }
        let deadline=Instant::now()+Duration::from_secs(10);
        loop{
            if self.0.iter_mut().all(|c|matches!(c.try_wait(),Ok(Some(_)))){break}
            if Instant::now()>=deadline{break}
            std::thread::sleep(Duration::from_millis(25));
        }
        for child in &mut self.0{
            if !matches!(child.try_wait(),Ok(Some(_))){let _=child.kill();let _=child.wait();}
        }
    }
}
fn read_toml(path:&Path)->Result<String>{
    let m=std::fs::metadata(path)?;
    if !m.is_file()||m.len()>1024*1024{return Err("invalid configuration file".into())}
    Ok(std::fs::read_to_string(path)?)
}
pub fn serve(path:&Path)->Result<()>{
    let path=std::fs::canonicalize(path)?;
    let base=path.parent().ok_or("missing config directory")?;
    let cfg:Config=toml::from_str(&read_toml(&path)?)?;
    if !cfg.listen.ip().is_loopback()||cfg.listen.port()==0||cfg.sites.is_empty()||cfg.sites.len()>64{return Err("loopback and 1..64 sites required".into())}
    let mut known=std::collections::HashSet::new();
    let mut sites=Vec::new();
    // Validate the entire configuration before starting any worker.
    for mut site in cfg.sites{
        if site.hosts.is_empty()||site.hosts.len()>128{return Err("invalid site hosts".into())}
        for h in &mut site.hosts{
            if !handoff::valid_host(h){return Err("invalid site host".into())}
            *h=h.to_ascii_lowercase();
            if !known.insert(h.clone()){return Err("duplicate site host".into())}
        }
        if known.len()>256{return Err("too many hosts".into())}
        site.runtime=std::fs::canonicalize(base.join(site.runtime))?;
        site.config=std::fs::canonicalize(base.join(site.config))?;
        if !site.runtime.is_file(){return Err("invalid runtime executable".into())}
        if site.env.keys().any(|k|!k.starts_with("PHRUNNER_")||k=="PHRUNNER_HANDOFF_READY_ACK"){return Err("invalid worker env key".into())}
        let worker:toml::Value=toml::from_str(&read_toml(&site.config)?)?;
        let server=worker.get("server").ok_or("worker server required")?;
        let listen:SocketAddr=server.get("listen").and_then(|v|v.as_str()).ok_or("worker listen required")?.parse()?;
        if listen!=cfg.listen||server.get("tls").is_some(){return Err("worker must share master address and use plaintext".into())}
        let mut hosts=server.get("hosts").and_then(|v|v.as_array()).ok_or("worker hosts required")?.iter().map(|v|v.as_str().map(str::to_ascii_lowercase).ok_or("invalid worker host")).collect::<std::result::Result<Vec<_>,_>>()?;
        hosts.sort();site.hosts.sort();
        if hosts!=site.hosts{return Err("worker/master host allowlist mismatch".into())}
        sites.push(site);
    }
    let mut children=Children(Vec::new());
    let mut routes=HashMap::new();
    let parent=std::process::id() as i32;
    for site in sites{
        let (master,worker)=UnixDatagram::pair()?;
        let fd=worker.as_raw_fd();
        let mut cmd=Command::new(&site.runtime);
        cmd.arg("--handoff-fd").arg(fd.to_string()).arg("--config").arg(&site.config)
            .env_clear().envs(&site.env).env("PHRUNNER_HANDOFF_READY_ACK","1");
        // Only async-signal-safe system calls between fork and exec.
        unsafe{cmd.pre_exec(move||{
            if libc::prctl(libc::PR_SET_PDEATHSIG,libc::SIGTERM)!=0{return Err(io::Error::last_os_error())}
            if libc::getppid()!=parent{return Err(io::Error::from_raw_os_error(libc::ESRCH))}
            if libc::fcntl(fd,libc::F_SETFD,0)<0{return Err(io::Error::last_os_error())}
            Ok(())
        });}
        children.0.push(cmd.spawn()?);
        drop(worker);
        master.set_read_timeout(Some(Duration::from_millis(100)))?;
        let deadline=Instant::now()+Duration::from_secs(15);
        let mut msg=[0u8;64];
        loop{
            if children.0.last_mut().unwrap().try_wait()?.is_some(){return Err("worker exited before ready".into())}
            match master.recv(&mut msg){
                Ok(n) if &msg[..n]==b"PHRUNNER-HANDOFF/1 READY"=>break,
                Ok(_)=>return Err("invalid worker readiness acknowledgment".into()),
                Err(e) if matches!(e.kind(),io::ErrorKind::WouldBlock|io::ErrorKind::TimedOut)=>{},
                Err(e)=>return Err(e.into())
            }
            if Instant::now()>=deadline{return Err("worker readiness timeout".into())}
        }
        master.set_read_timeout(None)?;
        master.set_nonblocking(true)?;
        let master=Arc::new(master);
        for h in site.hosts{routes.insert(h,master.clone());}
    }
    println!("PHRUNNER_MASTER_WORKERS_READY count={}",children.0.len());
    let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build()?;
    rt.block_on(async{
        tokio::select!{
            r=handoff::dispatch(cfg.listen,routes)=>r,
            r=async{
                loop{
                    tokio::time::sleep(Duration::from_millis(200)).await;
                    for child in &mut children.0{
                        if child.try_wait()?.is_some(){return Err(io::Error::other("worker exited; stopping prototype supervisor"))}
                    }
                }
            }=>r
        }
    })?;
    Ok(())
}
