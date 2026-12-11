//! Bounded, root-private stdout/stderr capture. Only the supervisor writes
//! files; children inherit pipes, never log file descriptors or paths.
use std::{fs::{self,File,OpenOptions},io::{self,Read,Seek,SeekFrom,Write},os::{fd::AsRawFd,unix::fs::{MetadataExt,OpenOptionsExt}},path::{Path,PathBuf}};
const LIMIT:u64=8*1024*1024;
const KEEP:usize=3;
const TURN:usize=64*1024;
fn invalid()->io::Error{io::Error::new(io::ErrorKind::InvalidData,"invalid process log path or file")}
fn checked(f:&File)->io::Result<()>{
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()>LIMIT{return Err(invalid())}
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
struct Log{dir:PathBuf,name:&'static str,file:File,len:u64}
impl Log{
    fn path(dir:&Path,name:&str,i:usize)->PathBuf{
        if i==0{dir.join(name)}else{dir.join(format!("{name}.{i}"))}
    }
    fn file(dir:&Path,name:&str)->io::Result<File>{
        let f=OpenOptions::new().append(true).create(true).mode(0o600)
            .custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(Self::path(dir,name,0))?;
        checked(&f)?;Ok(f)
    }
    fn open(dir:&Path,name:&'static str)->io::Result<Self>{
        private_dir(dir)?;
        for i in 0..=KEEP{let _=existing(&Self::path(dir,name,i))?;}
        let file=Self::file(dir,name)?;let len=file.metadata()?.len();
        Ok(Self{dir:dir.to_owned(),name,file,len})
    }
    fn rotate(&mut self)->io::Result<()>{
        self.file.sync_data()?;
        for i in 0..=KEEP{let _=existing(&Self::path(&self.dir,self.name,i))?;}
        for i in (0..KEEP).rev(){
            match fs::rename(Self::path(&self.dir,self.name,i),Self::path(&self.dir,self.name,i+1)){
                Ok(())=>{},Err(e) if e.kind()==io::ErrorKind::NotFound=>{},Err(e)=>return Err(e)
            }
        }
        self.file=Self::file(&self.dir,self.name)?;self.len=self.file.metadata()?.len();
        File::open(&self.dir)?.sync_all()
    }
    fn append(&mut self,mut data:&[u8])->io::Result<()>{
        while !data.is_empty(){
            if self.len==LIMIT{self.rotate()?;}
            let n=data.len().min((LIMIT-self.len) as usize);
            self.file.write_all(&data[..n])?;self.len+=n as u64;data=&data[n..];
        }
        Ok(())
    }
}
pub struct Logs{out:Log,err:Log}
impl Logs{
    pub fn open(dir:&Path)->io::Result<Self>{Ok(Self{out:Log::open(dir,"stdout.log")?,err:Log::open(dir,"stderr.log")?})}
    pub fn tail(&self,stderr:bool,bytes:usize)->io::Result<serde_json::Value>{
        use base64::Engine;
        if !(1..=32768).contains(&bytes){return Err(invalid())}
        let log=if stderr{&self.err}else{&self.out};let mut chunks=Vec::new();let mut remaining=bytes;
        for i in 0..=KEEP{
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
