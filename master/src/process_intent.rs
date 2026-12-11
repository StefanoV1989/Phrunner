//! Durable operator intent, held under the process journal's exclusive lock.
//! Never infer process liveness from a previous supervisor's saved PID.
use serde::{Deserialize,Serialize};
use std::{fs::{self,File,OpenOptions},io::{self,Read,Write},os::unix::fs::{MetadataExt,OpenOptionsExt},path::{Path,PathBuf},time::{SystemTime,UNIX_EPOCH}};
#[derive(Deserialize,Serialize)]
#[serde(deny_unknown_fields)]
struct Record{version:u8,desired_running:bool}
pub struct Intent{dir:PathBuf}
fn invalid()->io::Error{io::Error::new(io::ErrorKind::InvalidData,"invalid durable process intent")}
impl Intent{
    pub fn open(dir:&Path)->io::Result<Self>{
        crate::process_logs::private_dir(dir)?;
        Ok(Self{dir:dir.to_owned()})
    }
    pub fn read(&self)->io::Result<Option<bool>>{
        let f=match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(self.dir.join("desired.json")){
            Ok(f)=>f,Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(None),Err(e)=>return Err(e)
        };
        let m=f.metadata()?;
        if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()>1024{return Err(invalid())}
        let mut data=Vec::new();f.take(1025).read_to_end(&mut data)?;
        if data.len()>1024{return Err(invalid())}
        let r:Record=serde_json::from_slice(&data).map_err(io::Error::other)?;
        if r.version!=1{return Err(invalid())}
        Ok(Some(r.desired_running))
    }
    pub fn write(&self,value:bool)->io::Result<()>{
        if self.read()?==Some(value){return Ok(())}
        let bytes=serde_json::to_vec(&Record{version:1,desired_running:value}).map_err(io::Error::other)?;
        let stamp=SystemTime::now().duration_since(UNIX_EPOCH).map_err(io::Error::other)?.as_nanos();
        let tmp=self.dir.join(format!(".desired-{}-{stamp}",std::process::id()));
        let mut file=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&tmp)?;
        let result=(||{file.write_all(&bytes)?;file.sync_all()?;fs::rename(&tmp,self.dir.join("desired.json"))?;File::open(&self.dir)?.sync_all()})();
        if result.is_err(){let _=fs::remove_file(&tmp);}result
    }
}
