//! Bounded, root-private stdout/stderr capture. Only the supervisor writes
//! files; children inherit pipes, never log file descriptors or paths.
use std::{fs::{self,File,OpenOptions},io::{self,Read,Seek,SeekFrom,Write},os::{fd::AsRawFd,unix::fs::{MetadataExt,OpenOptionsExt}},path::{Path,PathBuf}};
use serde::{Deserialize,Serialize};
const HARD_LIMIT:u64=64*1024*1024;
const HARD_KEEP:usize=8;
fn default_mib()->u64{8}
fn default_rotations()->usize{3}
#[derive(Clone,Deserialize,Serialize)]
#[serde(deny_unknown_fields)]
pub struct Policy{
    #[serde(default="default_mib")] pub max_mib:u64,
    #[serde(default="default_rotations")] pub rotations:usize,
}
impl Default for Policy{fn default()->Self{Self{max_mib:default_mib(),rotations:default_rotations()}}}
impl Policy{
    pub fn validate(&self)->Result<(), &'static str>{
        if !(1..=64).contains(&self.max_mib)||self.rotations>HARD_KEEP||self.max_mib.saturating_mul((self.rotations+1) as u64)>128{return Err("invalid process log retention (maximum 256 MiB combined output)")}
        Ok(())
    }
    fn limit(&self)->u64{self.max_mib*1024*1024}
}
const TURN:usize=64*1024;
fn invalid()->io::Error{io::Error::new(io::ErrorKind::InvalidData,"invalid process log path or file")}
fn checked(f:&File)->io::Result<()>{
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()>HARD_LIMIT{return Err(invalid())}
    Ok(())
}
fn existing(p:&Path)->io::Result<Option<File>>{
    match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(p){
        Ok(f)=>{checked(&f)?;Ok(Some(f))},
        Err(e) if e.kind()==io::ErrorKind::NotFound=>Ok(None),
        Err(e)=>Err(e)
    }
}
pub fn private_dir(p:&Path)->io::Result<()>{
    if !p.is_absolute()||fs::canonicalize(p)?!=p{return Err(invalid())}
    for (i,a) in p.ancestors().enumerate(){
        let m=fs::symlink_metadata(a)?;
        if !m.is_dir()||m.uid()!=0||m.mode()&0o022!=0||(i==0&&m.mode()&0o777!=0o700){return Err(invalid())}
    }
    Ok(())
}
struct Log{dir:PathBuf,name:&'static str,file:File,len:u64,limit:u64,keep:usize}
impl Log{
    fn path(dir:&Path,name:&str,i:usize)->PathBuf{
        if i==0{dir.join(name)}else{dir.join(format!("{name}.{i}"))}
    }
    fn file(dir:&Path,name:&str)->io::Result<File>{
        let f=OpenOptions::new().append(true).create(true).mode(0o600)
            .custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(Self::path(dir,name,0))?;
        checked(&f)?;Ok(f)
    }
    fn open(dir:&Path,name:&'static str,policy:&Policy)->io::Result<Self>{
        private_dir(dir)?;policy.validate().map_err(io::Error::other)?;
        // Check all known paths before pruning, including archives beyond
        // the newly configured retention. Preserve the newest bytes.
        for i in 0..=HARD_KEEP{let _=existing(&Self::path(dir,name,i))?;}
        for i in 0..=HARD_KEEP{
            let path=Self::path(dir,name,i);
            if let Some(mut f)=existing(&path)?{
                if i>policy.rotations{fs::remove_file(&path)?;}
                else if f.metadata()?.len()>policy.limit(){
                    let mut nonce=[0u8;16];getrandom::getrandom(&mut nonce).map_err(|_|invalid())?;
                    let nonce:String=nonce.iter().map(|b|format!("{b:02x}")).collect();
                    let tmp=dir.join(format!(".log-retention-{nonce}"));
                    let mut out=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&tmp)?;
                    let result=(||->io::Result<()>{
                        f.seek(SeekFrom::End(-(policy.limit() as i64)))?;
                        io::copy(&mut f.take(policy.limit()),&mut out)?;
                        out.sync_all()?;fs::rename(&tmp,&path)?;Ok(())
                    })();
                    if result.is_err(){let _=fs::remove_file(&tmp);}result?;
                }
            }
        }
        File::open(dir)?.sync_all()?;
        let file=Self::file(dir,name)?;let len=file.metadata()?.len();
        Ok(Self{dir:dir.to_owned(),name,file,len,limit:policy.limit(),keep:policy.rotations})
    }
    fn rotate(&mut self)->io::Result<()>{
        self.file.sync_data()?;
        for i in 0..=self.keep{let _=existing(&Self::path(&self.dir,self.name,i))?;}
        if self.keep==0{
            self.file.set_len(0)?;self.len=0;self.file.sync_data()?;return Ok(())
        }
        for i in (0..self.keep).rev(){
            match fs::rename(Self::path(&self.dir,self.name,i),Self::path(&self.dir,self.name,i+1)){
                Ok(())=>{},Err(e) if e.kind()==io::ErrorKind::NotFound=>{},Err(e)=>return Err(e)
            }
        }
        self.file=Self::file(&self.dir,self.name)?;self.len=self.file.metadata()?.len();
        File::open(&self.dir)?.sync_all()
    }
    fn append(&mut self,mut data:&[u8])->io::Result<()>{
        while !data.is_empty(){
            if self.len==self.limit{self.rotate()?;}
            let n=data.len().min((self.limit-self.len) as usize);
            self.file.write_all(&data[..n])?;self.len+=n as u64;data=&data[n..];
        }
        Ok(())
    }
}
pub struct Logs{out:Log,err:Log}
impl Logs{
    pub fn open(dir:&Path,policy:&Policy)->io::Result<Self>{Ok(Self{out:Log::open(dir,"stdout.log",policy)?,err:Log::open(dir,"stderr.log",policy)?})}
    pub fn reconfigure(&mut self,policy:&Policy)->io::Result<()>{
        self.sync()?;let candidate=Self::open(&self.out.dir,policy)?;*self=candidate;Ok(())
    }
    pub fn tail(&self,stderr:bool,bytes:usize)->io::Result<serde_json::Value>{
        use base64::Engine;
        if !(1..=32768).contains(&bytes){return Err(invalid())}
        let log=if stderr{&self.err}else{&self.out};let mut chunks=Vec::new();let mut remaining=bytes;
        for i in 0..=log.keep{
            if remaining==0{break}
            let Some(mut file)=existing(&Log::path(&log.dir,log.name,i))?else{continue};
            let len=file.metadata()?.len();let n=len.min(remaining as u64) as usize;
            file.seek(SeekFrom::End(-(n as i64)))?;let mut chunk=vec![0;n];file.read_exact(&mut chunk)?;
            remaining-=n;chunks.push(chunk);
        }
        let data:Vec<u8>=chunks.into_iter().rev().flatten().collect();
        Ok(serde_json::json!({"stream":log.name,"encoding":"base64","bytes":data.len(),"data":base64::engine::general_purpose::STANDARD.encode(data)}))
    }
    pub fn sync(&self)->io::Result<()>{self.out.file.sync_data()?;self.err.file.sync_data()}
    pub fn drain<O:Read,E:Read>(&mut self,out:&mut Option<O>,err:&mut Option<E>)->io::Result<()>{
        pump(out,&mut self.out)?;pump(err,&mut self.err)
    }
}
pub fn nonblocking<T:AsRawFd>(pipe:&T)->io::Result<()>{
    let fd=pipe.as_raw_fd();
    let flags=unsafe{libc::fcntl(fd,libc::F_GETFL)};
    if flags<0||unsafe{libc::fcntl(fd,libc::F_SETFL,flags|libc::O_NONBLOCK)}<0{return Err(io::Error::last_os_error())}
    Ok(())
}
fn pump<R:Read>(pipe:&mut Option<R>,log:&mut Log)->io::Result<()>{
    let Some(p)=pipe.as_mut()else{return Ok(())};
    let mut buf=[0u8;8192];let mut remaining=TURN;
    while remaining>0{
        let cap=remaining.min(buf.len());
        match p.read(&mut buf[..cap]){
            Ok(0)=>{*pipe=None;return Ok(())},
            Ok(n)=>{log.append(&buf[..n])?;remaining-=n;},
            Err(e) if e.kind()==io::ErrorKind::WouldBlock=>return Ok(()),
            Err(e) if e.kind()==io::ErrorKind::Interrupted=>continue,
            Err(e)=>return Err(e)
        }
    }
    Ok(())
}
