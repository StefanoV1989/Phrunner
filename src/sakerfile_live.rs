//! Tenant-identity file observer. The pinned private root is never opened as
//! a privileged master. Request handlers read a compiled immutable snapshot.
use crate::sakerfile::Policy;
use std::{ffi::{CString,CStr},fs::File,io::{self,Read,Write},os::{fd::{AsRawFd,FromRawFd},unix::{fs::MetadataExt,net::UnixDatagram}},path::Path,sync::{Arc,RwLock,atomic::{AtomicBool,Ordering}},thread::{self,JoinHandle},time::{Duration,Instant,SystemTime,UNIX_EPOCH}};
const LIMIT:usize=16*1024;
const LOG_LIMIT:u64=1024*1024;
pub type Snapshot=Arc<RwLock<Option<Arc<Policy>>>>;
#[derive(PartialEq,Eq)]
enum Source{Missing,Bytes(Vec<u8>),Invalid(&'static str)}
fn open(root:&File,name:&CStr,flags:i32,mode:u32)->io::Result<File>{
    let fd=unsafe{libc::openat(root.as_raw_fd(),name.as_ptr(),flags|libc::O_CLOEXEC|libc::O_NOFOLLOW|libc::O_NONBLOCK,mode)};
    if fd<0{return Err(io::Error::last_os_error())}
    Ok(unsafe{File::from_raw_fd(fd)})
}
fn source(root:&File)->Source{
    let f=match open(root,c"SakerFile",libc::O_RDONLY,0){
        Ok(f)=>f,
        Err(e) if e.kind()==io::ErrorKind::NotFound=>return Source::Missing,
        Err(_)=>return Source::Invalid("E_OPEN"),
    };
    match f.metadata(){
        Ok(m) if m.is_file()&&m.nlink()==1&&m.len()<=LIMIT as u64=>{},
        _=>return Source::Invalid("E_FILE"),
    }
    let mut buf=Vec::new();
    if f.take((LIMIT+1) as u64).read_to_end(&mut buf).is_err(){return Source::Invalid("E_READ")}
    if buf.len()>LIMIT{return Source::Invalid("E_SIZE")}
    Source::Bytes(buf)
}
fn diagnostic(root:&File,line:usize,code:&str,had_valid:bool){
    let ms=SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis();
    let action=if had_valid{"last-good"}else{"default-front-controller"};
    let record=format!("ts_unix_ms={ms} severity=ERROR file=SakerFile line={line} code={code} action={action}\n");
    // Reject symlinks, special files and existing hard links before append.
    // This is tenant-writable diagnostics, not authoritative audit evidence.
    let result=(||->io::Result<()>{
        let mut f=open(root,c"SakerFile.errors.log",libc::O_WRONLY|libc::O_CREAT|libc::O_APPEND,0o600)?;
        let m=f.metadata()?;
        if !m.is_file()||m.nlink()!=1||m.uid()!=unsafe{libc::geteuid()}||m.mode()&0o077!=0||m.len().saturating_add(record.len() as u64)>LOG_LIMIT{
            return Err(io::Error::other("unsafe or full diagnostic log"))
        }
        f.write_all(record.as_bytes())
    })();
    if result.is_err(){eprintln!("PHRUNNER_SAKERFILE_DIAGNOSTIC_UNAVAILABLE code={code} action={action}");}
}

pub struct StateClient{sock:UnixDatagram,broken:bool}
impl StateClient{
    pub fn new(sock:UnixDatagram)->io::Result<Self>{
        sock.set_nonblocking(false)?;
        sock.set_read_timeout(Some(Duration::from_secs(3)))?;
        sock.set_write_timeout(Some(Duration::from_secs(3)))?;
        Ok(Self{sock,broken:false})
    }
    fn exchange(&mut self,request:&[u8])->io::Result<Vec<u8>>{
        if self.broken{return Err(io::Error::other("policy state channel unavailable"))}
        let result=(||->io::Result<Vec<u8>>{
            if self.sock.send(request)?!=request.len(){return Err(io::Error::other("short policy state request"))}
            let mut buf=vec![0;LIMIT+2];let n=self.sock.recv(&mut buf)?;
            if n==0||n>LIMIT+1{return Err(io::Error::other("invalid policy state reply"))}
            buf.truncate(n);Ok(buf)
        })();
        // Never consume a stale ACK following a timeout on this channel.
        if result.is_err(){self.broken=true}
        result
    }
    fn load(&mut self)->io::Result<Option<Vec<u8>>>{
        let response=self.exchange(b"G")?;
        match response.as_slice(){
            b"M"=>Ok(None),
            [b'S',bytes @ ..]=>Ok(Some(bytes.to_vec())),
            _=>Err(io::Error::other("invalid policy state response")),
        }
    }
    fn commit(&mut self,bytes:&[u8])->io::Result<()>{
        let mut request=Vec::with_capacity(bytes.len()+1);request.push(b'P');request.extend_from_slice(bytes);
        match self.exchange(&request)?.as_slice(){
            b"A"=>Ok(()),
            b"R"=>Err(io::Error::from(io::ErrorKind::WouldBlock)),
            b"E"=>Err(io::Error::other("policy state save rejected")),
            _=>{self.broken=true;Err(io::Error::other("invalid policy state acknowledgment"))}
        }
    }
}

struct Loader{root:File,snapshot:Snapshot,last:Option<Source>,valid:bool,state:Option<StateClient>,retry_after:Option<Instant>,save_reported:bool}
impl Loader{
    fn restore(&mut self)->io::Result<()>{
        if let Some(state)=self.state.as_mut(){
            if let Some(bytes)=state.load()?{
                let source=std::str::from_utf8(&bytes).map_err(|_|io::Error::other("invalid protected policy UTF8"))?;
                let policy=Policy::compile(source).map_err(|_|io::Error::other("invalid protected policy grammar"))?;
                self.publish(policy)?;
                self.last=Some(Source::Bytes(bytes));
                eprintln!("PHRUNNER_SAKERFILE_STATE_RESTORED");
            }
        }
        Ok(())
    }
    fn publish(&mut self,p:Policy)->io::Result<()>{
        let empty=p.is_empty();
        let mut slot=self.snapshot.write().map_err(|_|io::Error::other("routing snapshot poisoned"))?;
        *slot=if empty{None}else{Some(Arc::new(p))};
        self.valid=true;Ok(())
    }
    fn update(&mut self){
        if self.retry_after.is_some_and(|t|Instant::now()<t){return}
        let next=source(&self.root);
        if self.last.as_ref()==Some(&next){return}
        match &next{
            Source::Missing if !self.valid=>{},
            Source::Missing=>diagnostic(&self.root,0,"E_REMOVED",true),
            Source::Invalid(code)=>diagnostic(&self.root,0,code,self.valid),
            Source::Bytes(bytes)=>match std::str::from_utf8(bytes){
                Err(_)=>diagnostic(&self.root,0,"E_UTF8",self.valid),
                Ok(s)=>match Policy::compile(s){
                    Err(e)=>diagnostic(&self.root,e.line,e.code,self.valid),
                    Ok(p)=>{
                        if let Some(state)=self.state.as_mut(){
                            if let Err(e)=state.commit(bytes){
                                if !self.save_reported&&e.kind()!=io::ErrorKind::WouldBlock{
                                    diagnostic(&self.root,0,"E_STATE_SAVE",self.valid);self.save_reported=true;
                                }
                                self.retry_after=Some(Instant::now()+Duration::from_secs(1));return
                            }
                        }
                        self.retry_after=None;self.save_reported=false;
                        if self.publish(p).is_err(){eprintln!("PHRUNNER_SAKERFILE_SNAPSHOT_POISONED");}
                    }
                }
            }
        }
        self.last=Some(next);
    }
}
fn watch(root:&File)->io::Result<File>{
    let raw=unsafe{libc::inotify_init1(libc::IN_NONBLOCK|libc::IN_CLOEXEC)};
    if raw<0{return Err(io::Error::last_os_error())}
    let f=unsafe{File::from_raw_fd(raw)};
    let path=CString::new(format!("/proc/self/fd/{}",root.as_raw_fd())).unwrap();
    let mask=libc::IN_CLOSE_WRITE|libc::IN_MOVED_TO|libc::IN_MOVED_FROM|libc::IN_DELETE|libc::IN_ATTRIB|libc::IN_CREATE|libc::IN_MOVE_SELF|libc::IN_DELETE_SELF;
    if unsafe{libc::inotify_add_watch(f.as_raw_fd(),path.as_ptr(),mask)}<0{return Err(io::Error::last_os_error())}
    Ok(f)
}
pub struct Watcher{pub snapshot:Snapshot,stop:Arc<AtomicBool>,thread:Option<JoinHandle<()>>}
impl Watcher{
    pub fn start(root:&Path,state:Option<StateClient>)->io::Result<Self>{
        let root=File::open(root)?;
        if !root.metadata()?.is_dir(){return Err(io::Error::other("invalid private root"))}
        let mut fd=match watch(&root){Ok(f)=>Some(f),Err(_)=>{eprintln!("PHRUNNER_SAKERFILE_WATCH_FALLBACK");None}};
        let snapshot=Arc::new(RwLock::new(None));
        let mut loader=Loader{root,snapshot:snapshot.clone(),last:None,valid:false,state,retry_after:None,save_reported:false};
        loader.restore()?;
        loader.update();
        if loader.state.is_some()&&!loader.valid&&loader.retry_after.is_some(){
            return Err(io::Error::other("initial valid policy could not be persisted"))
        }
        let stop=Arc::new(AtomicBool::new(false));
        let signal=stop.clone();
        let thread=thread::Builder::new().name("sakerfile-watch".into()).spawn(move||{
            let mut last=Instant::now();let mut buf=[0u8;8192];
            while !signal.load(Ordering::Acquire){
                thread::park_timeout(Duration::from_millis(250));
                if signal.load(Ordering::Acquire){break}
                let mut broken=false;
                let dirty=match fd.as_mut(){
                    Some(f)=>match f.read(&mut buf){
                        Ok(n)=>n>0,
                        Err(e) if e.kind()==io::ErrorKind::WouldBlock=>false,
                        Err(_)=>{broken=true;true},
                    },
                    None=>false,
                };
                if broken{fd=None;}
                // Periodic reconciliation covers overflow/lost watch and
                // unsupported filesystems; no filesystem access per request.
                if dirty||last.elapsed()>=Duration::from_secs(5){loader.update();last=Instant::now();}
            }
        })?;
        Ok(Self{snapshot,stop,thread:Some(thread)})
    }
}
impl Drop for Watcher{
    fn drop(&mut self){
        self.stop.store(true,Ordering::Release);
        if let Some(t)=self.thread.take(){t.thread().unpark();let _=t.join();}
    }
}
