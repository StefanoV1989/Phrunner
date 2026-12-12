//! Durable operator intent, held under the process journal's exclusive lock.
//! Never infer process liveness from a previous supervisor's saved PID.
use serde::{Deserialize,Serialize};
use std::{fs::{self,File,OpenOptions},io::{self,Read,Write},os::unix::fs::{MetadataExt,OpenOptionsExt},path::{Path,PathBuf},time::{SystemTime,UNIX_EPOCH}};
use crate::process_manager::{Outcome,Phase};
#[derive(Clone,Debug,PartialEq,Eq,Deserialize,Serialize)]
#[serde(deny_unknown_fields)]
pub struct Record{
    version:u8,
    pub desired_running:bool,
    #[serde(default)] pub terminal:Option<Phase>,
    #[serde(default)] pub consecutive_failures:u32,
    #[serde(default)] pub last_outcome:Option<Outcome>,
}
impl Record{
    fn new(desired_running:bool,terminal:Option<Phase>,consecutive_failures:u32,last_outcome:Option<Outcome>)->Self{Self{version:1,desired_running,terminal,consecutive_failures,last_outcome}}
    fn validate(&self)->io::Result<()>{
        if self.version!=1||self.consecutive_failures>1001||self.terminal.is_some_and(|p|!matches!(p,Phase::Stopped|Phase::Completed|Phase::Failed))||self.desired_running&&self.terminal.is_some(){return Err(invalid())}
        Ok(())
    }
}
pub struct Intent{dir:PathBuf}
fn invalid()->io::Error{io::Error::new(io::ErrorKind::InvalidData,"invalid durable process intent")}
impl Intent{
    pub fn open(dir:&Path)->io::Result<Self>{
        crate::process_logs::private_dir(dir)?;
        Ok(Self{dir:dir.to_owned()})
    }
    pub fn read(&self)->io::Result<Option<bool>>{Ok(self.snapshot()?.map(|r|r.desired_running))}
    pub fn snapshot(&self)->io::Result<Option<Record>>{
        let f=match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(self.dir.join("desired.json")){
            Ok(f)=>f,Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(None),Err(e)=>return Err(e)
        };
        let m=f.metadata()?;
        if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()>1024{return Err(invalid())}
        let mut data=Vec::new();f.take(1025).read_to_end(&mut data)?;
        if data.len()>1024{return Err(invalid())}
        let r:Record=serde_json::from_slice(&data).map_err(io::Error::other)?;
        r.validate()?;
        Ok(Some(r))
    }
    pub fn write(&self,value:bool)->io::Result<()>{
        self.persist(value,if value{None}else{Some(Phase::Stopped)},0,None)
    }
    pub fn persist(&self,running:bool,terminal:Option<Phase>,failures:u32,outcome:Option<Outcome>)->io::Result<()>{
        let record=Record::new(running,terminal,failures,outcome);record.validate()?;
        if self.snapshot()?.as_ref()==Some(&record){return Ok(())}
        let bytes=serde_json::to_vec(&record).map_err(io::Error::other)?;
        let stamp=SystemTime::now().duration_since(UNIX_EPOCH).map_err(io::Error::other)?.as_nanos();
        let tmp=self.dir.join(format!(".desired-{}-{stamp}",std::process::id()));
        let mut file=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&tmp)?;
        let result=(||{file.write_all(&bytes)?;file.sync_all()?;fs::rename(&tmp,self.dir.join("desired.json"))?;File::open(&self.dir)?.sync_all()})();
        if result.is_err(){let _=fs::remove_file(&tmp);}result
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn old_intent_and_terminal_state(){
        let r:Record=serde_json::from_str(r#"{"version":1,"desired_running":true}"#).unwrap();
        assert!(r.validate().is_ok());assert_eq!(r.consecutive_failures,0);
        let r=Record::new(false,Some(Phase::Failed),11,Some(Outcome::Exit(2)));
        assert!(r.validate().is_ok());assert_eq!(serde_json::from_slice::<Record>(&serde_json::to_vec(&r).unwrap()).unwrap(),r);
        assert!(Record::new(true,Some(Phase::Failed),0,None).validate().is_err());
    }
}
