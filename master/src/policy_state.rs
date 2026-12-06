//! Root-side bounded persistence broker. Never opens an application path
//! or compiles tenant regex. One inherited private channel, one fixed state.
use std::{fs::{self,File,OpenOptions},io::{self,Read,Write},os::{fd::AsRawFd,unix::{fs::{MetadataExt,OpenOptionsExt},net::UnixDatagram}},path::{Path,PathBuf},sync::{Arc,atomic::{AtomicBool,Ordering}},thread::{self,JoinHandle},time::{Duration,Instant}};
const LIMIT:usize=16*1024;
fn invalid(s:&str)->io::Error{io::Error::new(io::ErrorKind::InvalidData,s)}
fn check(m:&fs::Metadata)->io::Result<()>{
    if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o077!=0{return Err(invalid("invalid protected policy state"))}
    Ok(())
}
fn load(path:&Path)->io::Result<Option<Vec<u8>>>{
    let f=match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path){
        Ok(f)=>f,Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(None),Err(e)=>return Err(e)
    };
    let m=f.metadata()?;check(&m)?;
    if m.len()>LIMIT as u64{return Err(invalid("policy state exceeds limit"))}
    let mut bytes=Vec::new();f.take((LIMIT+1) as u64).read_to_end(&mut bytes)?;
    if bytes.len()>LIMIT{return Err(invalid("policy state exceeds limit"))}
    Ok(Some(bytes))
}
fn save(path:&Path,bytes:&[u8],counter:u64)->io::Result<()>{
    let dir=path.parent().ok_or_else(||invalid("missing state directory"))?;
    let name=path.file_name().and_then(|n|n.to_str()).ok_or_else(||invalid("invalid state name"))?;
    let tmp=dir.join(format!("{name}.tmp-{}-{counter}",std::process::id()));
    let mut f=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&tmp)?;
    let result=(||->io::Result<()>{
        f.write_all(bytes)?;f.sync_all()?;fs::rename(&tmp,path)?;
        Ok(())
    })();
    if result.is_err(){let _=fs::remove_file(&tmp);return result}
    if let Err(e)=File::open(dir).and_then(|d|d.sync_all()){eprintln!("PHRUNNER_POLICY_STATE_DURABILITY_WARNING: {e}");}
    Ok(())
}
pub struct Prepared{path:PathBuf,lock:File,socket:UnixDatagram,initial:Option<Vec<u8>>}
impl Prepared{
    pub fn new(config:&Path,uid:u32)->io::Result<(Self,UnixDatagram)>{
        let dir=config.parent().ok_or_else(||invalid("missing config directory"))?;
        crate::observer::check_dir(dir)?;
        let name=config.file_name().and_then(|n|n.to_str()).ok_or_else(||invalid("invalid config name"))?;
        if name.len()>128{return Err(invalid("config name too long for protected state"))}
        let path=dir.join(format!(".{name}.{uid}.sakerfile.last-good"));
        let lockpath=dir.join(format!(".{name}.{uid}.sakerfile.lock"));
        let lock=OpenOptions::new().read(true).write(true).create(true).mode(0o600).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(lockpath)?;
        check(&lock.metadata()?)?;
        if unsafe{libc::flock(lock.as_raw_fd(),libc::LOCK_EX|libc::LOCK_NB)}!=0{return Err(io::Error::last_os_error())}
        let initial=load(&path)?;
        let (socket,peer)=UnixDatagram::pair()?;
        socket.set_read_timeout(Some(Duration::from_millis(200)))?;
        socket.set_write_timeout(Some(Duration::from_millis(200)))?;
        Ok((Self{path,lock,socket,initial},peer))
    }
    pub fn start(self)->io::Result<Broker>{
        let stop=Arc::new(AtomicBool::new(false));let signal=stop.clone();
        let thread=thread::Builder::new().name("sakerfile-state".into()).spawn(move||{
            let Self{path,lock:_lock,socket,initial}=self;
            let mut current=initial;let mut count=0u64;let mut last_save:Option<Instant>=None;
            let mut buf=[0u8;LIMIT+2];
            while !signal.load(Ordering::Acquire){
                let n=match socket.recv(&mut buf){
                    Ok(n)=>n,Err(e) if matches!(e.kind(),io::ErrorKind::WouldBlock|io::ErrorKind::TimedOut)=>continue,
                    Err(_)=>break,
                };
                if n==1&&buf[0]==b'G'{
                    let mut response=Vec::new();
                    if let Some(bytes)=current.as_ref(){response.push(b'S');response.extend_from_slice(bytes)}else{response.push(b'M')}
                    let _=socket.send(&response);
                }else if n>=1&&n<=LIMIT+1&&buf[0]==b'P'{
                    let bytes=&buf[1..n];
                    if current.as_deref()==Some(bytes){let _=socket.send(b'A');continue}
                    if last_save.is_some_and(|t|t.elapsed()<Duration::from_millis(500)){let _=socket.send(b'R');continue}
                    last_save=Some(Instant::now());count=count.wrapping_add(1);
                    match save(&path,bytes,count){
                        Ok(())=>{current=Some(bytes.to_vec());let _=socket.send(b'A');}
                        Err(e)=>{eprintln!("PHRUNNER_POLICY_STATE_SAVE_FAILED: {e}");let _=socket.send(b'E');}
                    }
                }else{let _=socket.send(b'E');}
            }
        })?;
        Ok(Broker{stop,thread:Some(thread)})
    }
}
pub struct Broker{stop:Arc<AtomicBool>,thread:Option<JoinHandle<()>>}
impl Drop for Broker{
    fn drop(&mut self){self.stop.store(true,Ordering::Release);if let Some(t)=self.thread.take(){let _=t.join();}}
}
