//! Durable ownership for exactly one process cgroup, under the journal lock.
//! Persist the random group identity BEFORE creating the group or spawning.
use serde::{Deserialize,Serialize};
use std::{fs::{self,File,OpenOptions},io::{self,Read,Write},os::unix::fs::{MetadataExt,OpenOptionsExt},path::{Path,PathBuf}};
#[derive(Deserialize,Serialize)]
#[serde(deny_unknown_fields)]
struct Record{version:u8,parent:PathBuf,uid:u32,name:String,nonce:String,#[serde(default)] http:bool}
pub struct Owner{dir:PathBuf,parent:PathBuf,uid:u32,name:String,http:bool}
fn invalid()->io::Error{io::Error::new(io::ErrorKind::InvalidData,"invalid process cgroup owner record")}
impl Owner{
    pub fn open(dir:&Path,parent:&Path,uid:u32,name:&str)->io::Result<Self>{
        crate::process_logs::private_dir(dir)?;
        if !crate::process_manager::safe_name(name){return Err(invalid())}
        Ok(Self{dir:dir.to_owned(),parent:parent.to_owned(),uid,name:name.to_owned(),http:false})
    }
    pub fn http(dir:&Path,parent:&Path,uid:u32)->io::Result<Self>{let mut owner=Self::open(dir,parent,uid,"http-master")?;owner.http=true;Ok(owner)}
    pub fn recover(&self)->io::Result<()>{
        let file=match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(self.dir.join("cgroup-owner.json")){
            Ok(f)=>f,Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(()),Err(e)=>return Err(e)
        };
        let m=file.metadata()?;
        if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()>8192{return Err(invalid())}
        let mut data=Vec::new();file.take(8193).read_to_end(&mut data)?;
        if data.len()>8192{return Err(invalid())}
        let r:Record=serde_json::from_slice(&data).map_err(|_|invalid())?;
        if r.version!=1||r.parent!=self.parent||r.uid!=self.uid||r.name!=self.name||r.http!=self.http{return Err(invalid())}
        if self.http{crate::cgroup::Group::recover_http(&self.parent,self.uid,&r.nonce)?;}else{crate::cgroup::Group::recover_process(&self.parent,self.uid,&self.name,&r.nonce)?;}
        Ok(())
    }
    pub fn reserve(&self)->io::Result<String>{
        self.recover()?;
        let mut bytes=[0u8;16];
        getrandom::getrandom(&mut bytes).map_err(|_|invalid())?;
        let nonce:String=bytes.iter().map(|b|format!("{b:02x}")).collect();
        let record=Record{version:1,parent:self.parent.clone(),uid:self.uid,name:self.name.clone(),nonce:nonce.clone(),http:self.http};
        let data=serde_json::to_vec(&record).map_err(|_|invalid())?;
        if data.len()>8192{return Err(invalid())}
        let temp=self.dir.join(format!(".cgroup-owner-{nonce}"));
        let mut f=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&temp)?;
        let result=(||{f.write_all(&data)?;f.sync_all()?;fs::rename(&temp,self.dir.join("cgroup-owner.json"))?;File::open(&self.dir)?.sync_all()})();
        if result.is_err(){let _=fs::remove_file(&temp);}
        result?;Ok(nonce)
    }
}

pub fn lock_master(root:&Path)->io::Result<File>{
    use std::os::fd::AsRawFd;
    crate::process_logs::private_dir(root)?;
    let f=OpenOptions::new().read(true).write(true).create(true).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(root.join(".master-recovery.lock"))?;
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()!=0{return Err(invalid())}
    if unsafe{libc::flock(f.as_raw_fd(),libc::LOCK_EX|libc::LOCK_NB)}!=0{return Err(io::Error::last_os_error())}
    Ok(f)
}
// Caller must hold the master recovery lock for this state root until
// its HTTP groups have been cleaned up.
pub fn reserve_http(root:&Path,parent:&Path,uid:u32)->io::Result<String>{
    use std::os::unix::fs::DirBuilderExt;
    let dir=root.join(format!("http-site-{uid}"));
    match fs::DirBuilder::new().mode(0o700).create(&dir){
        Ok(())=>{File::open(root)?.sync_all()?;},
        Err(e) if e.kind()==io::ErrorKind::AlreadyExists=>{},
        Err(e)=>return Err(e)
    }
    Owner::http(&dir,parent,uid)?.reserve()
}
