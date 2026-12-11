//! Site-scoped registry, deliberately independent of worker generations.
//! The master never opens a worker-provided pathname or reads file contents.
use crate::{download_registry::{Binding,Options,Registry,Lease,Error},download_wire::{self,Code,FileInfo,Proof,Request,Response}};
use std::{collections::HashMap,fs::File,io,os::{fd::{AsRawFd,OwnedFd},unix::{fs::MetadataExt,net::UnixStream}},sync::{Arc,atomic::{AtomicU64,Ordering}},time::{Duration,Instant}};
const MAX_FILE:u64=16*1024*1024*1024;
const MAX_LEASES:usize=128;
struct Budget{used:Arc<AtomicU64>,bytes:u64}
impl Drop for Budget{fn drop(&mut self){self.used.fetch_sub(self.bytes,Ordering::AcqRel);}}
struct Stored{file:File,info:FileInfo,_budget:Option<Budget>}
pub struct SiteBroker{registry:Arc<Registry<Stored>>,memory:Arc<AtomicU64>,disk:Arc<AtomicU64>}
struct Channel{registry:Arc<Registry<Stored>>,memory:Arc<AtomicU64>,disk:Arc<AtomicU64>,leases:HashMap<u64,(String,Lease<Stored>)>,next:u64}
impl Drop for Channel{
    fn drop(&mut self){
        // A dead worker cannot establish how many bytes reached Hyper. Do not
        // release a potentially completed one-use link for replay.
        for (_, (token,_)) in self.leases.drain(){self.registry.revoke(&token);}
    }
}
fn code(e:Error)->Code{match e{Error::Invalid=>Code::Invalid,Error::Unavailable=>Code::Unavailable,Error::Busy=>Code::Busy,Error::Capacity=>Code::Capacity,Error::Entropy=>Code::Entropy}}
fn binding(p:&Proof)->Result<Binding,Error>{
    if p.credential.as_ref().is_some_and(|s|s.len()!=43||!s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'-'|b'_'))){return Err(Error::Invalid)}
    Binding::new(p.credential.as_deref().map(str::as_bytes),p.ip)
}
fn valid_name(s:&str)->bool{!s.is_empty()&&s.len()<=255&&!s.starts_with('.')&&s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'_'|b'-'|b'.'))}
fn stored(fd:OwnedFd,filename:String,memory:&Arc<AtomicU64>,disk:&Arc<AtomicU64>)->Result<Stored,Error>{
    if !valid_name(&filename){return Err(Error::Invalid)}
    let file=File::from(fd);let flags=unsafe{libc::fcntl(file.as_raw_fd(),libc::F_GETFL)};
    if flags<0||flags&libc::O_PATH!=0||flags&libc::O_ACCMODE==libc::O_WRONLY{return Err(Error::Invalid)}
    let m=file.metadata().map_err(|_|Error::Invalid)?;
    if !m.is_file()||m.nlink()>1||m.len()>MAX_FILE{return Err(Error::Invalid)}
    let info=FileInfo{filename,len:m.len(),dev:m.dev(),ino:m.ino(),mtime:m.mtime(),mtime_ns:m.mtime_nsec(),ctime:m.ctime(),ctime_ns:m.ctime_nsec(),links:m.nlink()};
    let budget=if m.nlink()==0{
        if m.len()>64*1024*1024{return Err(Error::Invalid)}
        let (used,limit)=if m.len()<=1024*1024{(memory,64*1024*1024)}else{(disk,512*1024*1024)};
        let bytes=m.len().div_ceil(1024).max(1)*1024;
        used.fetch_update(Ordering::AcqRel,Ordering::Acquire,|v|v.checked_add(bytes).filter(|n|*n<=limit)).map_err(|_|Error::Capacity)?;
        Some(Budget{used:used.clone(),bytes})
    }else{None};
    Ok(Stored{file,info,_budget:budget})
}
fn unchanged(s:&Stored)->bool{
    s.file.metadata().is_ok_and(|m|m.is_file()&&m.len()==s.info.len&&m.dev()==s.info.dev&&m.ino()==s.info.ino&&m.mtime()==s.info.mtime&&m.mtime_nsec()==s.info.mtime_ns&&m.ctime()==s.info.ctime&&m.ctime_nsec()==s.info.ctime_ns&&m.nlink()==s.info.links)
}
impl SiteBroker{
    pub fn new(capacity:usize)->Result<Arc<Self>,Error>{Ok(Arc::new(Self{registry:Registry::new(capacity)?,memory:Arc::new(AtomicU64::new(0)),disk:Arc::new(AtomicU64::new(0))}))}
    pub fn cleanup(&self)->usize{self.registry.cleanup(Instant::now())}
    pub fn serve(&self,socket:UnixStream)->io::Result<()>{
        socket.set_write_timeout(Some(Duration::from_secs(2)))?;
        let mut channel=Channel{registry:self.registry.clone(),memory:self.memory.clone(),disk:self.disk.clone(),leases:HashMap::new(),next:1};
        loop{
            let Some((request,fd))=download_wire::receive::<Request>(&socket)?else{return Ok(())};
            let result=channel.handle(request,fd);
            match result{
                Ok((response,descriptor))=>download_wire::send(&socket,&response,descriptor.as_ref().map(|f|f.as_raw_fd()))?,
                Err(e)=>download_wire::send(&socket,&Response::Error{code:code(e)},None)?
            }
        }
    }
}
impl Channel{
    fn handle(&mut self,request:Request,fd:Option<OwnedFd>)->Result<(Response,Option<File>),Error>{
        let now=Instant::now();
        // Stale leases must not pin the quota/FD budget until channel exit.
        self.leases.retain(|_,(_,lease)|lease.live(now));
        if !matches!(&request,Request::Issue{..})&&fd.is_some(){return Err(Error::Invalid)}
        match request{
            Request::Issue{filename,ttl,count,resume,proof}=>{
                let value=stored(fd.ok_or(Error::Invalid)?,filename,&self.memory,&self.disk)?;let len=value.info.len;
                let options=Options{ttl:Duration::from_secs(ttl.into()),max_downloads:count,resume,binding:binding(&proof)?};
                let token=self.registry.issue(value,len,options,now)?;
                Ok((Response::Issued{token},None))
            },
            Request::Inspect{token,proof}=>{
                let (value,_)=self.registry.inspect(&token,&binding(&proof)?,now)?;
                if !unchanged(&value){self.registry.revoke(&token);return Err(Error::Unavailable)}
                Ok((Response::File{info:value.info.clone()},Some(value.file.try_clone().map_err(|_|Error::Capacity)?)))
            },
            Request::Acquire{token,proof,start,end}=>{
                if self.leases.len()>=MAX_LEASES{return Err(Error::Capacity)}
                let next=self.next.checked_add(1).ok_or(Error::Capacity)?;
                let lease=self.registry.acquire(&token,&binding(&proof)?,start,end,now)?;
                if !unchanged(&lease.value){self.registry.revoke(&token);return Err(Error::Unavailable)}
                let id=self.next;self.next=next;self.leases.insert(id,(token,lease));
                Ok((Response::Acquired{lease:id},None))
            },
            Request::Live{lease}=>{
                let live=self.leases.get(&lease).is_some_and(|(_,l)|l.live(now));
                Ok((Response::Live{live},None))
            },
            Request::Finish{lease,emitted}=>{
                let (token,lease)=self.leases.remove(&lease).ok_or(Error::Unavailable)?;
                match lease.finish(emitted,now){
                    Ok(consumed)=>Ok((Response::Finished{consumed},None)),
                    Err(e)=>{self.registry.revoke(&token);Err(e)}
                }
            },
            Request::Revoke{token}=>Ok((Response::Revoked{revoked:self.registry.revoke(&token)},None)),
        }
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    use std::io::Write;
    fn proof()->Proof{Proof{credential:Some("A".repeat(43)),ip:None}}
    fn request(s:&UnixStream,r:Request,fd:Option<&File>)->(Response,Option<OwnedFd>){
        download_wire::send(s,&r,fd.map(|f|f.as_raw_fd())).unwrap();
        download_wire::receive(s).unwrap().unwrap()
    }
    fn client(site:Arc<SiteBroker>)->(UnixStream,std::thread::JoinHandle<()>){
        let (a,b)=UnixStream::pair().unwrap();let t=std::thread::spawn(move||site.serve(b).unwrap());(a,t)
    }
    #[test]fn generations_share_one_lease_and_other_site_cannot_read(){
        let site=SiteBroker::new(4).unwrap();let (a,ta)=client(site.clone());let (b,tb)=client(site);
        let (other,to)=client(SiteBroker::new(4).unwrap());
        let fd=unsafe{libc::memfd_create(c"broker-test".as_ptr(),libc::MFD_CLOEXEC)};
        assert!(fd>=0);use std::os::fd::FromRawFd;let mut f=unsafe{File::from_raw_fd(fd)};f.write_all(b"hello world").unwrap();
        let (Response::Issued{token},_)=request(&a,Request::Issue{filename:"a.pdf".into(),ttl:300,count:1,resume:true,proof:proof()},Some(&f))else{panic!("issue")};
        assert!(matches!(request(&other,Request::Inspect{token:token.clone(),proof:proof()},None).0,Response::Error{code:Code::Unavailable}));
        let (Response::File{info},Some(copy))=request(&b,Request::Inspect{token:token.clone(),proof:proof()},None)else{panic!("inspect")};
        assert_eq!(info.len,11);use std::os::unix::fs::FileExt;let mut data=[0;11];File::from(copy).read_exact_at(&mut data,0).unwrap();assert_eq!(&data,b"hello world");
        let (Response::Acquired{lease},_)=request(&a,Request::Acquire{token:token.clone(),proof:proof(),start:0,end:5},None)else{panic!("acquire")};
        assert!(matches!(request(&b,Request::Acquire{token:token.clone(),proof:proof(),start:5,end:11},None).0,Response::Error{code:Code::Busy}));
        assert!(matches!(request(&a,Request::Finish{lease,emitted:5},None).0,Response::Finished{consumed:false}));
        let (Response::Acquired{lease},_)=request(&b,Request::Acquire{token:token.clone(),proof:proof(),start:5,end:11},None)else{panic!("second acquire")};
        assert!(matches!(request(&b,Request::Finish{lease,emitted:6},None).0,Response::Finished{consumed:true}));
        assert!(matches!(request(&a,Request::Inspect{token,proof:proof()},None).0,Response::Error{code:Code::Unavailable}));
        drop(a);drop(b);drop(other);ta.join().unwrap();tb.join().unwrap();to.join().unwrap();
    }
    #[test]fn dead_generation_revokes_uncertain_lease(){
        let site=SiteBroker::new(2).unwrap();let (a,ta)=client(site.clone());let (b,tb)=client(site);
        use std::os::fd::FromRawFd;let fd=unsafe{libc::memfd_create(c"broker-crash".as_ptr(),libc::MFD_CLOEXEC)};assert!(fd>=0);
        let mut f=unsafe{File::from_raw_fd(fd)};f.write_all(b"x").unwrap();
        let (Response::Issued{token},_)=request(&a,Request::Issue{filename:"a.pdf".into(),ttl:300,count:1,resume:false,proof:proof()},Some(&f))else{panic!()};
        assert!(matches!(request(&a,Request::Acquire{token:token.clone(),proof:proof(),start:0,end:1},None).0,Response::Acquired{..}));
        drop(a);ta.join().unwrap();
        assert!(matches!(request(&b,Request::Inspect{token,proof:proof()},None).0,Response::Error{code:Code::Unavailable}));
        drop(b);tb.join().unwrap();
    }
}
