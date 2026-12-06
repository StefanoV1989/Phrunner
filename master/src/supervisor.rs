//! Trusted loopback-only prototype supervisor. Optional distinct Linux UID/GID, no public bind or hot reload yet.
use crate::handoff;
use serde::Deserialize;
use std::{collections::HashMap,io,net::SocketAddr,os::{fd::AsRawFd,unix::{fs::MetadataExt,net::UnixDatagram,process::CommandExt}},path::{Path,PathBuf},process::{Child,Command},sync::Arc,time::{Duration,Instant}};
type Result<T>=std::result::Result<T,Box<dyn std::error::Error>>;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Config{listen:SocketAddr,sites:Vec<Site>,#[serde(default)] tls:bool,#[serde(default)] isolate_users:bool}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Site{hosts:Vec<String>,runtime:PathBuf,config:PathBuf,#[serde(default)] env:HashMap<String,String>,uid:Option<u32>,gid:Option<u32>}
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
// Privileged mode trusts only administrator-owned immutable paths. Canonical
// target and each ancestor must be protected against tenant replacement.
fn protected(path:&Path,private:bool)->Result<()>{
    for (i,p) in path.ancestors().enumerate(){
        let m=std::fs::symlink_metadata(p)?;
        if m.uid()!=0||m.mode()&0o022!=0||m.file_type().is_symlink()||
            (i==0&&(!m.is_file()||m.mode()&0o6000!=0||private&&m.mode()&0o077!=0))||
            (i>0&&!m.is_dir()){
            return Err("isolated mode requires protected root-owned paths and private master config".into())
        }
    }
    Ok(())
}
pub fn serve(path:&Path)->Result<()>{
    let path=std::fs::canonicalize(path)?;
    let base=path.parent().ok_or("missing config directory")?;
    let cfg:Config=toml::from_str(&read_toml(&path)?)?;
    let root=unsafe{libc::geteuid()}==0;
    if root!=cfg.isolate_users{return Err("root requires isolate_users=true; isolated mode requires root launcher".into())}
    if cfg.isolate_users{protected(&path,true)?;}
    if !cfg.listen.ip().is_loopback()||cfg.listen.port()==0||cfg.sites.is_empty()||cfg.sites.len()>64{return Err("loopback and 1..64 sites required".into())}
    let mut known=std::collections::HashSet::new();
    let mut sites=Vec::new();
    let mut uids=std::collections::HashSet::new();let mut gids=std::collections::HashSet::new();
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
        if cfg.isolate_users{
            let uid=site.uid.ok_or("isolated site uid required")?;let gid=site.gid.ok_or("isolated site gid required")?;
            if uid<1000||gid<1000||uid==u32::MAX||gid==u32::MAX||!uids.insert(uid)||!gids.insert(gid){return Err("distinct nonprivileged site uid/gid required".into())}
            protected(&site.runtime,false)?;protected(&site.config,false)?;
            let m=std::fs::metadata(&site.config)?;
            if m.gid()!=gid||m.mode()&0o007!=0{return Err("worker config must be root-owned and private to its site group".into())}
        }else if site.uid.is_some()||site.gid.is_some(){return Err("uid/gid require isolated mode".into())}
        if site.env.keys().any(|k|!k.starts_with("PHRUNNER_")||k=="PHRUNNER_HANDOFF_READY_ACK"){return Err("invalid worker env key".into())}
        let worker:toml::Value=toml::from_str(&read_toml(&site.config)?)?;
        let server=worker.get("server").ok_or("worker server required")?;
        let listen:SocketAddr=server.get("listen").and_then(|v|v.as_str()).ok_or("worker listen required")?.parse()?;
        if listen!=cfg.listen||server.get("tls").is_some()!=cfg.tls{return Err("worker must share master address and TLS mode".into())}
        let mut hosts=server.get("hosts").and_then(|v|v.as_array()).ok_or("worker hosts required")?.iter().map(|v|v.as_str().map(str::to_ascii_lowercase).ok_or("invalid worker host")).collect::<std::result::Result<Vec<_>,_>>()?;
        hosts.sort();site.hosts.sort();
        if hosts!=site.hosts{return Err("worker/master host allowlist mismatch".into())}
        sites.push(site);
    }
    let mut children=Children(Vec::new());
    let mut routes=HashMap::new();
    let mut channels=Vec::new();
    let parent=std::process::id() as i32;
    for site in sites{
        let (master,worker)=UnixDatagram::pair()?;
        let fd=worker.as_raw_fd();
        let identity=site.uid.zip(site.gid);
        let mut cmd=Command::new(&site.runtime);
        cmd.arg("--handoff-fd").arg(fd.to_string()).arg("--config").arg(&site.config)
            .env_clear().envs(&site.env).env("PHRUNNER_HANDOFF_READY_ACK","1");
        // Only async-signal-safe system calls between fork and exec.
        unsafe{cmd.pre_exec(move||{
            if let Some((uid,gid))=identity{
                // Supplementary groups must be removed BEFORE permanently dropping identity.
                if libc::setgroups(0,std::ptr::null())!=0||libc::setresgid(gid,gid,gid)!=0||libc::setresuid(uid,uid,uid)!=0{return Err(io::Error::last_os_error())}
                if libc::geteuid()!=uid||libc::getegid()!=gid{return Err(io::Error::from_raw_os_error(libc::EPERM))}
            }
            if libc::prctl(libc::PR_SET_NO_NEW_PRIVS,1,0,0,0)!=0{return Err(io::Error::last_os_error())}
            let core=libc::rlimit{rlim_cur:0,rlim_max:0};
            if libc::setrlimit(libc::RLIMIT_CORE,&core)!=0{return Err(io::Error::last_os_error())}
            if identity.is_some(){
                let mut current:libc::rlimit=std::mem::zeroed();
                if libc::getrlimit(libc::RLIMIT_NOFILE,&mut current)!=0{return Err(io::Error::last_os_error())}
                let limit=current.rlim_max.min(4096);
                let files=libc::rlimit{rlim_cur:limit,rlim_max:limit};
                if libc::setrlimit(libc::RLIMIT_NOFILE,&files)!=0{return Err(io::Error::last_os_error())}
            }
            // Linux clears PDEATHSIG on credential changes; set it afterwards.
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
        channels.push(master.clone());
        for h in site.hosts{routes.insert(h,master.clone());}
    }
    println!("PHRUNNER_MASTER_WORKERS_READY count={}",children.0.len());
    let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build()?;
    let mut reported=std::collections::HashSet::new();
    rt.block_on(async{
        tokio::select!{
            r=handoff::dispatch_mode(cfg.listen,routes,cfg.tls)=>r,
            r=async{
                loop{
                    tokio::time::sleep(Duration::from_millis(200)).await;
                    for (child,channel) in children.0.iter_mut().zip(&channels){
                        if child.try_wait()?.is_some()&&reported.insert(child.id()){
                            let _=channel.shutdown(std::net::Shutdown::Both);
                            eprintln!("PHRUNNER_WORKER_EXIT pid={} (other sites remain active)",child.id());
                        }
                    }
                    if reported.len()==children.0.len(){return Err(io::Error::other("all workers exited"))
                    }
                }
            }=>r
        }
    })?;
    Ok(())
}
