//! Optional fleet owned by the native master. No thread or filesystem
//! access when the feature is disabled. Root provisions the state directory.
use crate::{cgroup::Limits,managed_process::ManagedProcess,process_manager::Definition,process_logs::private_dir};
use serde::Deserialize;
use std::{collections::HashSet,fs::DirBuilder,io,os::unix::fs::DirBuilderExt,path::Path,sync::{Arc,atomic::{AtomicBool,Ordering}},thread::{self,JoinHandle},time::{Duration,Instant}};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Spec{
    pub command:Definition,
    pub limits:Limits,
    #[serde(default)] pub auto_start:bool,
}
pub const MAX_PROCESSES:usize=64;
pub type Prepared=Vec<(ManagedProcess,bool)>;
fn invalid(s:&str)->io::Error{io::Error::new(io::ErrorKind::InvalidInput,s)}
pub fn prepare(root:&Path,parent:&Path,uid:u32,gid:u32,specs:Vec<Spec>)->io::Result<Prepared>{
    private_dir(root)?;
    if specs.len()>MAX_PROCESSES{return Err(invalid("too many site processes"))}
    let mut names=HashSet::new();
    for s in &specs{
        s.command.validate().map_err(invalid)?;s.limits.validate()?;
        if !names.insert(&s.command.name){return Err(invalid("duplicate site process name"))}
    }
    drop(names);
    let mut out=Vec::new();
    for s in specs{
        let dir=root.join(format!("site-{uid}-{}",s.command.name));
        match DirBuilder::new().mode(0o700).create(&dir){
            Ok(())=>{},Err(e) if e.kind()==io::ErrorKind::AlreadyExists=>{},Err(e)=>return Err(e)
        }
        private_dir(&dir)?;
        let p=ManagedProcess::new(s.command,uid,gid,parent,s.limits,&dir)?;
        out.push((p,s.auto_start));
    }
    Ok(out)
}
pub struct Fleet{stop:Arc<AtomicBool>,thread:Option<JoinHandle<()>>}
impl Fleet{
    pub fn start(mut processes:Prepared)->io::Result<Option<Self>>{
        if processes.is_empty(){return Ok(None)}
        let stop=Arc::new(AtomicBool::new(false));let signal=stop.clone();
        let thread=thread::Builder::new().name("saker-process-manager".into()).spawn(move||{
            for (p,auto) in &mut processes{
                if signal.load(Ordering::Acquire){break}
                if p.boot(*auto).is_err(){eprintln!("SAKER_PROCESS_BOOT_FAILED");}
            }
            while !signal.load(Ordering::Acquire){
                for (p,_) in &mut processes{
                    if !p.faulted(){let _=p.poll();}
                }
                thread::sleep(Duration::from_millis(50));
            }
            for (p,_) in &mut processes{let _=p.shutdown();}
            // Common shutdown deadline caps the graceful wait. Dropping
            // remaining handles forcibly cleans the owned cgroups.
            let deadline=Instant::now()+Duration::from_secs(30);
            while Instant::now()<deadline&&processes.iter().any(|(p,_)|p.pid().is_some()){
                for (p,_) in &mut processes{if !p.faulted(){let _=p.poll();}}
                thread::sleep(Duration::from_millis(25));
            }
            for (p,_) in &mut processes{if p.pid().is_some(){let _=p.force_shutdown();}}
        })?;
        Ok(Some(Self{stop,thread:Some(thread)}))
    }
}
impl Drop for Fleet{
    fn drop(&mut self){
        self.stop.store(true,Ordering::Release);
        if let Some(t)=self.thread.take(){if t.join().is_err(){eprintln!("SAKER_PROCESS_MANAGER_PANICKED");}}
    }
}
