//! Bounded tenant-local deployment watcher. Never open application content or
//! traverse symlinks; only background metadata reconciliation. The HTTP path
//! reads an atomic generation and never accesses the filesystem.
use std::{collections::BTreeMap,ffi::CString,fs::{self,File},io::{self,Read},os::{fd::{AsRawFd,FromRawFd},unix::{ffi::OsStrExt,fs::MetadataExt}},path::{Path,PathBuf},sync::{Arc,atomic::{AtomicBool,AtomicU64,Ordering}},thread::{self,JoinHandle},time::{Duration,Instant}};
const MAX_ENTRIES:usize=100_000;
const MAX_DIRS:usize=8192;
const MAX_DEPTH:usize=64;
const MAX_PATH_BYTES:usize=32*1024*1024;
const RECONCILE:Duration=Duration::from_secs(30);
const TICK:Duration=Duration::from_millis(200);
const MARKER:&str=".phrunner-generation";
type Fingerprint=(u64,u64,u32,u64,i64,i64,i64,i64);
type Snapshot=BTreeMap<PathBuf,Fingerprint>;
fn error(msg:&str)->io::Error{io::Error::other(msg)}
pub fn default_excludes()->Vec<PathBuf>{
    [".git","node_modules","storage/logs","storage/framework/cache","storage/framework/sessions",
     "storage/framework/views","public/uploads","SakerFile.errors.log"].into_iter().map(PathBuf::from).collect()
}
pub fn validate_excludes(excludes:&[PathBuf])->io::Result<()>{
    if excludes.len()>128{return Err(error("too many persistent watch exclusions"))}
    for path in excludes{
        if path.as_os_str().is_empty()||path.as_os_str().as_bytes().len()>1024||
            !path.components().all(|c|matches!(c,std::path::Component::Normal(_)))||
            path==Path::new(MARKER)||Path::new("public/index.php").starts_with(path){
            return Err(error("invalid persistent watch exclusion"))
        }
    }
    Ok(())
}
fn ignored(relative:&Path,excludes:&[PathBuf])->bool{
    excludes.iter().any(|p|relative.starts_with(p))
}
fn fingerprint(m:&fs::Metadata)->Fingerprint{
    (m.dev(),m.ino(),m.mode(),m.len(),m.mtime(),m.mtime_nsec(),m.ctime(),m.ctime_nsec())
}
fn inotify()->io::Result<File>{
    let raw=unsafe{libc::inotify_init1(libc::IN_NONBLOCK|libc::IN_CLOEXEC)};
    if raw<0{return Err(io::Error::last_os_error())}
    Ok(unsafe{File::from_raw_fd(raw)})
}
fn watch(fd:&File,path:&Path)->io::Result<()>{
    let path=CString::new(path.as_os_str().as_bytes()).map_err(|_|error("invalid watch path"))?;
    let mask=libc::IN_CLOSE_WRITE|libc::IN_MOVED_TO|libc::IN_MOVED_FROM|libc::IN_DELETE|
        libc::IN_ATTRIB|libc::IN_CREATE|libc::IN_MOVE_SELF|libc::IN_DELETE_SELF|libc::IN_ONLYDIR|libc::IN_DONT_FOLLOW;
    if unsafe{libc::inotify_add_watch(fd.as_raw_fd(),path.as_ptr(),mask)}<0{return Err(io::Error::last_os_error())}
    Ok(())
}
// Build a fresh watch set while scanning: changes to already visited
// directories are queued in the new FD. Every scan is bounded. The root
// belongs to this unprivileged satellite, not to the privileged master.
fn scan(root:&Path,excludes:&[PathBuf],require_marker:bool)->io::Result<(Snapshot,Option<File>)>{
    let mut fd=inotify().ok();
    let mut snapshot=Snapshot::new();
    let mut pending=vec![(PathBuf::new(),0usize)];
    let mut dirs=0usize;let mut entries=0usize;let mut bytes=0usize;
    while let Some((relative,depth))=pending.pop(){
        dirs+=1;
        if depth>MAX_DEPTH||dirs>MAX_DIRS{return Err(error("persistent watch directory limit exceeded"))}
        let path=root.join(&relative);
        if !fs::symlink_metadata(&path)?.is_dir(){return Err(error("persistent watch directory changed"))}
        if fd.as_ref().is_some_and(|f|watch(f,&path).is_err()){fd=None;}
        for entry in fs::read_dir(&path)?{
            let entry=entry?;
            entries+=1;
            if entries>MAX_ENTRIES{return Err(error("persistent watch entry limit exceeded"))}
            let rel=relative.join(entry.file_name());
            if ignored(&rel,excludes){continue}
            bytes=bytes.saturating_add(rel.as_os_str().as_bytes().len());
            if bytes>MAX_PATH_BYTES{return Err(error("persistent watch path budget exceeded"))}
            let m=fs::symlink_metadata(entry.path())?;
            if m.is_dir(){pending.push((rel,depth+1));}
            else if m.is_file()||m.file_type().is_symlink(){snapshot.insert(rel,fingerprint(&m));}
        }
    }
    // An explicit deployment marker remains mandatory, and must not be
    // a symlink or special file. Its metadata is in the snapshot too.
    match fs::symlink_metadata(root.join(MARKER)){
        Ok(m) if m.is_file()=>{},
        Err(e) if !require_marker&&e.kind()==io::ErrorKind::NotFound=>{},
        _=>return Err(error("invalid persistent generation marker")),
    }
    Ok((snapshot,fd))
}
fn drain(fd:&mut File)->bool{
    let mut dirty=false;let mut buf=[0u8;16384];
    // Bounded drain; a flood cannot monopolize the observer.
    for _ in 0..16{
        match fd.read(&mut buf){
            Ok(n) if n>0=>dirty=true,
            Ok(_)=>return true,
            Err(e) if e.kind()==io::ErrorKind::WouldBlock=>return dirty,
            Err(e) if e.kind()==io::ErrorKind::Interrupted=>continue,
            Err(_)=>return true,
        }
    }
    dirty
}
pub struct Watcher{stop:Arc<AtomicBool>,thread:Option<JoinHandle<()>>}
impl Watcher{
    pub fn start(root:PathBuf,excludes:Vec<PathBuf>,generation:Arc<AtomicU64>,cache:Arc<crate::http_cache::Cache>,require_marker:bool)->io::Result<Self>{
        validate_excludes(&excludes)?;
        let (mut current,mut fd)=scan(&root,&excludes,require_marker)?;
        if fd.is_none(){eprintln!("SAKER_PERSISTENT_WATCH_POLL_FALLBACK");}
        generation.store(1,Ordering::Release);
        let stop=Arc::new(AtomicBool::new(false));let signal=stop.clone();
        let thread=thread::Builder::new().name("saker-bootstrap-watch".into()).spawn(move||{
            let mut epoch=1u64;let mut valid=true;let mut last=Instant::now();
            while !signal.load(Ordering::Acquire){
                thread::park_timeout(TICK);
                if signal.load(Ordering::Acquire){break}
                let dirty=fd.as_mut().is_some_and(drain);
                let interval=if fd.is_some()&&valid{RECONCILE}else{Duration::from_secs(1)};
                if !dirty&&last.elapsed()<interval{continue}
                last=Instant::now();
                match scan(&root,&excludes,require_marker){
                    Ok((next,newfd))=>{
                        fd=newfd;
                        if !valid||next!=current{
                            // Fence stale cached responses before publishing
                            // the new generation. Old cache tickets are invalid.
                            generation.store(0,Ordering::Release);
                            if !cache.clear(){valid=false;continue}
                            let Some(next_epoch)=epoch.checked_add(1)else{return};
                            epoch=next_epoch;
                            current=next;valid=true;
                            generation.store(epoch,Ordering::Release);
                            eprintln!("SAKER_PERSISTENT_GENERATION epoch={epoch}");
                        }
                    }
                    Err(_)=>{
                        generation.store(0,Ordering::Release);
                        if valid{let _=cache.clear();eprintln!("SAKER_PERSISTENT_WATCH_UNAVAILABLE");}
                        valid=false;
                    }
                }
            }
        })?;
        Ok(Self{stop,thread:Some(thread)})
    }
}
impl Drop for Watcher{
    fn drop(&mut self){self.stop.store(true,Ordering::Release);if let Some(t)=self.thread.take(){t.thread().unpark();let _=t.join();}}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn exclusions_are_relative_and_cannot_hide_marker_or_index(){
        for p in ["../escape","/tmp","public",".phrunner-generation","public/index.php"]{
            assert!(validate_excludes(&[p.into()]).is_err(),"{p}");
        }
        assert!(validate_excludes(&default_excludes()).is_ok());
    }
}
