//! Bounded tenant-local deployment watcher. Reads only bounded Madosho files;
//! all other files are observed through background metadata reconciliation. The HTTP path
//! reads an atomic generation and never accesses the filesystem.
use std::{collections::BTreeMap,ffi::CString,fs::{self,File},io::{self,Read},os::{fd::{AsRawFd,FromRawFd},unix::{ffi::OsStrExt,fs::MetadataExt}},path::{Path,PathBuf},sync::{Arc,Mutex,atomic::{AtomicBool,AtomicU64,Ordering}},thread::{self,JoinHandle},time::{Duration,Instant}};
const MAX_ENTRIES:usize=100_000;
const MAX_DIRS:usize=8192;
const MAX_DEPTH:usize=64;
const MAX_PATH_BYTES:usize=32*1024*1024;
const RECONCILE:Duration=Duration::from_secs(30);
const TICK:Duration=Duration::from_millis(200);
const MARKER:&str=".phrunner-generation";
type Fingerprint=(u64,u64,u32,u64,i64,i64,i64,i64);
#[derive(Default, PartialEq, Eq)]
struct Snapshot {
    local:BTreeMap<PathBuf,Fingerprint>,
    extra:crate::observer_scope::Extras,
}
fn changed_entries<K:Ord,V:Eq>(old:&BTreeMap<K,V>,new:&BTreeMap<K,V>)->usize{
    old.iter().filter(|(path,stamp)|new.get(*path)!=Some(*stamp)).count()
        +new.keys().filter(|path|!old.contains_key(*path)).count()
}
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
        libc::IN_ATTRIB|libc::IN_CREATE|libc::IN_MOVE_SELF|libc::IN_DELETE_SELF|libc::IN_ONLYDIR;
    if unsafe{libc::inotify_add_watch(fd.as_raw_fd(),path.as_ptr(),mask)}<0{return Err(io::Error::last_os_error())}
    Ok(())
}
// Build a fresh watch set while scanning: changes to already visited
// directories are queued in the new FD. Every scan is bounded. The root
// belongs to this unprivileged satellite, not to the privileged master.
fn scan(scope:&File,app_relative:&Path,excludes:&[PathBuf],require_marker:bool,stale:impl Fn()->bool)->io::Result<(Snapshot,Option<File>)>{
    let mut fd=inotify().ok();
    let project=crate::observer_scope::subdir(scope,app_relative)?;
    let config=crate::observer_scope::settings(&project)?;
    let mut snapshot=Snapshot {
        extra:crate::observer_scope::extras(scope,app_relative,&config.extra,true)?,
        ..Default::default()
    };
    let mut pending=vec![(PathBuf::new(),0usize)];
    let mut dirs=0usize;let mut entries=0usize;let mut bytes=0usize;
    while let Some((relative,depth))=pending.pop(){
        if stale(){return Err(io::ErrorKind::Interrupted.into())}
        dirs+=1;
        if depth>MAX_DEPTH||dirs>MAX_DIRS{return Err(error("persistent watch directory limit exceeded"))}
        let directory=crate::observer_scope::subdir(&project,&relative)?;
        let path=PathBuf::from(format!("/proc/self/fd/{}",directory.as_raw_fd()));
        if depth>0 && config.isekai==Some(true)
            && crate::observer_scope::settings(&directory)?.isekai.is_some() {
            // The parent's directory is watched for changes to membership.
            // Watch the boundary directory only for changes to its Madosho
            // via periodic reconciliation, never descend into its files.
            continue;
        }
        if fd.as_ref().is_some_and(|f|watch(f,&path).is_err()){fd=None;}
        for entry in fs::read_dir(&path)?{
            if stale(){return Err(io::ErrorKind::Interrupted.into())}
            let entry=entry?;
            entries+=1;
            if entries>MAX_ENTRIES{return Err(error("persistent watch entry limit exceeded"))}
            let rel=relative.join(entry.file_name());
            if ignored(&rel,excludes){continue}
            bytes=bytes.saturating_add(rel.as_os_str().as_bytes().len());
            if bytes>MAX_PATH_BYTES{return Err(error("persistent watch path budget exceeded"))}
            let m=fs::symlink_metadata(entry.path())?;
            if m.is_dir(){pending.push((rel,depth+1));}
            else if m.is_file()||m.file_type().is_symlink(){snapshot.local.insert(rel,fingerprint(&m));}
        }
    }
    // An explicit deployment marker remains mandatory, and must not be
    // a symlink or special file. Its metadata is in the snapshot too.
    match fs::symlink_metadata(format!("/proc/self/fd/{}/{MARKER}",project.as_raw_fd())){
        Ok(m) if m.is_file()=>{},
        Err(e) if !require_marker&&e.kind()==io::ErrorKind::NotFound=>{},
        _=>return Err(error("invalid persistent generation marker")),
    }
    if crate::observer_scope::settings(&project)?!=config {
        return Err(io::Error::new(io::ErrorKind::InvalidData,"observer config changed during scan"));
    }
    Ok((snapshot,fd))
}
// Boundary discovery is deliberately separate from the parent file snapshot.
// Scan only directory entries and exact Madosho declarations, including below
// explicit false boundaries. An error in a child discovery does not invalidate
// the parent's published generation or give the child routing authority.
fn discover_apps(scope:&File,app_relative:&Path,excludes:&[PathBuf],stale:impl Fn()->bool)->io::Result<std::collections::BTreeSet<PathBuf>>{
    let project=crate::observer_scope::subdir(scope,app_relative)?;
    let mut found=std::collections::BTreeSet::new();
    let mut pending=vec![(PathBuf::new(),0usize)];
    let(mut dirs,mut entries,mut bytes)=(0usize,0usize,0usize);
    while let Some((relative,depth))=pending.pop(){
        if stale(){return Err(io::ErrorKind::Interrupted.into())}
        dirs+=1;
        if dirs>MAX_DIRS||depth>MAX_DEPTH{return Err(error("observer discovery directory limit"))}
        let directory=crate::observer_scope::subdir(&project,&relative)?;
        if depth>0&&crate::observer_scope::settings(&directory)?.isekai==Some(true){
            found.insert(relative.clone());
        }
        let path=PathBuf::from(format!("/proc/self/fd/{}",directory.as_raw_fd()));
        for item in fs::read_dir(path)?{
            if stale(){return Err(io::ErrorKind::Interrupted.into())}
            let item=item?;
            entries+=1;
            if entries>MAX_ENTRIES{return Err(error("observer discovery entry limit"))}
            if !item.file_type()?.is_dir(){continue}
            let rel=relative.join(item.file_name());
            if ignored(&rel,excludes){continue}
            bytes=bytes.saturating_add(rel.as_os_str().as_bytes().len());
            if bytes>MAX_PATH_BYTES{return Err(error("observer discovery path limit"))}
            pending.push((rel,depth+1));
        }
    }
    Ok(found)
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
// Serializes generation publication against an explicit fence; filesystem
// operations are never performed under this lock.
struct RefreshFence {
    wanted:AtomicU64,
    publish:Mutex<()>,
    generation:Arc<AtomicU64>,
    cache:Arc<crate::http_cache::Cache>,
}
impl RefreshFence {
    fn version(&self)->u64{self.wanted.load(Ordering::Acquire)}
    fn fence(&self)->bool{
        self.generation.store(0,Ordering::Release);
        self.cache.clear()
    }
    #[allow(dead_code)] // Wired by the future authenticated admin channel.
    fn request(&self)->io::Result<u64>{
        let _lock=self.publish.lock().map_err(|_|error("deployment fence poisoned"))?;
        let next=self.version().checked_add(1).ok_or_else(||error("deployment refresh overflow"))?;
        self.wanted.store(next,Ordering::Release);
        if !self.fence(){return Err(error("deployment cache fence failed"))}
        Ok(next)
    }
    fn complete(&self,ticket:u64,epoch:u64)->bool{
        let Ok(_lock)=self.publish.lock()else{return false};
        if self.version()!=ticket||!self.fence(){return false}
        self.generation.store(epoch,Ordering::Release);
        true
    }
    fn failed(&self,ticket:u64,clear:bool)->bool{
        let Ok(_lock)=self.publish.lock()else{return false};
        if self.version()!=ticket{return false}
        self.generation.store(0,Ordering::Release);
        if clear{let _=self.cache.clear();}
        true
    }
}

pub struct Watcher{
    stop:Arc<AtomicBool>,
    thread:Option<JoinHandle<()>>,
    #[allow(dead_code)]
    refresh:Arc<RefreshFence>,
}
impl Watcher{
    pub fn start(root:PathBuf,scope_root:PathBuf,excludes:Vec<PathBuf>,generation:Arc<AtomicU64>,cache:Arc<crate::http_cache::Cache>,require_marker:bool)->io::Result<Self>{
        validate_excludes(&excludes)?;
        let app_relative=root.strip_prefix(&scope_root).map_err(|_|error("invalid tenant observer root"))?.to_owned();
        let scope=File::open(scope_root)?;
        let (mut current,mut fd)=scan(&scope,&app_relative,&excludes,require_marker,||false)?;
        if fd.is_none(){eprintln!("SAKER_PERSISTENT_WATCH_POLL_FALLBACK");}
        generation.store(1,Ordering::Release);
        let refresh=Arc::new(RefreshFence{wanted:AtomicU64::new(0),publish:Mutex::new(()),generation,cache});
        let fence=refresh.clone();
        let stop=Arc::new(AtomicBool::new(false));let signal=stop.clone();
        let thread=thread::Builder::new().name("saker-bootstrap-watch".into()).spawn(move||{
            let mut epoch=1u64;let mut valid=true;let mut last=Instant::now();let mut handled=0u64;let mut last_extra=Instant::now();let mut config_error=false;
            let mut last_discovery:Option<Instant>=None;let mut discovered=std::collections::BTreeSet::new();let mut discovery_error=false;
            while !signal.load(Ordering::Acquire){
                if fence.version()==handled{thread::park_timeout(TICK);}
                if signal.load(Ordering::Acquire){break}
                let ticket=fence.version();
                if last_discovery.is_none_or(|last|last.elapsed()>=RECONCILE){
                    last_discovery=Some(Instant::now());
                    match discover_apps(&scope,&app_relative,&excludes,||signal.load(Ordering::Relaxed)||fence.version()!=ticket){
                        Ok(next)=>{
                            if next!=discovered {
                                eprintln!("TENSEKAI_OBSERVER_NESTED_APPLICATIONS count={}",next.len());
                                discovered=next;
                            }
                            discovery_error=false;
                        },
                        Err(e) if e.kind()==io::ErrorKind::Interrupted=>{},
                        Err(_)=>{
                            if !discovery_error{eprintln!("TENSEKAI_OBSERVER_DISCOVERY_RETAINED");}
                            discovery_error=true;
                        }
                    }
                }
                if signal.load(Ordering::Acquire){break}
                if fence.version()!=ticket{continue}
                let forced=ticket!=handled;
                let dirty=fd.as_mut().is_some_and(drain);
                let interval=if fd.is_some()&&valid{RECONCILE}else{Duration::from_secs(1)};
                let extra_changed=if !current.extra.is_empty() && last_extra.elapsed()>=Duration::from_secs(1) {
                    last_extra=Instant::now();
                    !crate::observer_scope::extras(&scope,&app_relative,current.extra.keys(),false)
                        .is_ok_and(|next| next==current.extra)
                }else{false};
                if !forced&&!dirty&&!extra_changed&&last.elapsed()<interval{continue}
                last=Instant::now();
                let result=scan(&scope,&app_relative,&excludes,require_marker,||signal.load(Ordering::Relaxed)||fence.version()!=ticket);
                if signal.load(Ordering::Acquire){break}
                if fence.version()!=ticket{continue}
                match result{
                    Ok((next,newfd))=>{
                        config_error=false;
                        if forced||!valid||next!=current{
                            let Some(next_epoch)=epoch.checked_add(1)else{return};
                            if !fence.complete(ticket,next_epoch){valid=false;handled=ticket;continue}
                            epoch=next_epoch;
                            let reason=if forced{"manual"}else{"filesystem"};
                            let changes=changed_entries(&current.local,&next.local)
                                +changed_entries(&current.extra,&next.extra);
                            current=next;valid=true;
                            eprintln!("SAKER_PERSISTENT_GENERATION epoch={epoch} reason={reason} changed_entries={changes}");
                        }
                        fd=newfd;
                    }
                    Err(e) if e.kind()==io::ErrorKind::InvalidData && !forced=>{
                        // Partial or invalid declarations must not drop an
                        // existing subtree boundary or publish a new epoch.
                        if !config_error {eprintln!("TENSEKAI_OBSERVER_CONFIG_RETAINED");}
                        config_error=true;
                    }
                    Err(_)=>{
                        if fence.failed(ticket,valid)&&valid{eprintln!("SAKER_PERSISTENT_WATCH_UNAVAILABLE");}
                        valid=false;
                    }
                }
                handled=ticket;
            }
        })?;
        Ok(Self{stop,thread:Some(thread),refresh})
    }

    pub(crate) fn refresh_ticket(&self)->u64{self.refresh.version()}

    // In-process only. Passing a directory and authenticating the caller
    // belongs to the supervisor, not to this tenant-local object.
    #[allow(dead_code)]
    pub(crate) fn request_refresh(&self)->io::Result<u64>{
        let ticket=self.refresh.request()?;
        if let Some(t)=&self.thread{t.thread().unpark();}
        Ok(ticket)
    }
}
impl Drop for Watcher{
    fn drop(&mut self){self.stop.store(true,Ordering::Release);if let Some(t)=self.thread.take(){t.thread().unpark();let _=t.join();}}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn explicit_fence_rejects_stale_completion() {
        let generation=Arc::new(AtomicU64::new(1));
        let cache=Arc::new(crate::http_cache::Cache::new(4096,4,512));
        let fence=RefreshFence{wanted:AtomicU64::new(0),publish:Mutex::new(()),generation:generation.clone(),cache};
        let first=fence.version();
        let second=fence.request().unwrap();
        assert_eq!(generation.load(Ordering::Acquire),0);
        assert!(!fence.complete(first,2));
        let third=fence.request().unwrap();
        assert!(!fence.complete(second,2));
        assert!(fence.complete(third,2));
        assert_eq!(generation.load(Ordering::Acquire),2);
    }
    #[test]
    fn real_watcher_refresh_reconciles_even_without_file_changes(){
        let root=std::env::temp_dir().join(format!("tensekai-watcher-test-{}",std::process::id()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup{fn drop(&mut self){let _=fs::remove_dir_all(&self.0);}}
        let _cleanup=Cleanup(root.clone());
        let generation=Arc::new(AtomicU64::new(0));
        let cache=Arc::new(crate::http_cache::Cache::new(4096,4,512));
        let key=crate::http_cache::Key::new("a.test","/index.php","/index.php",None).unwrap();
        let now=Instant::now();
        let old=cache.epoch().unwrap();
        assert!(cache.insert(key.clone(),old,Default::default(),Arc::from(&b"old release"[..]),Duration::from_secs(30),now));
        let watcher=Watcher::start(root.clone(),root,vec![],generation.clone(),cache.clone(),false).unwrap();
        assert_eq!(generation.load(Ordering::Acquire),1);
        assert_eq!(watcher.request_refresh().unwrap(),1);
        assert!(cache.get(&key,old,now).is_none());
        assert!(!cache.insert(key,old,Default::default(),Arc::from(&b"late fill"[..]),Duration::from_secs(30),now));
        let start=Instant::now();
        while generation.load(Ordering::Acquire)!=2{
            assert!(start.elapsed()<Duration::from_secs(5),"refresh never reconciled");
            thread::sleep(Duration::from_millis(10));
        }
    }
    #[test]
    fn nested_mode_and_external_files_are_scoped() {
        let root = std::env::temp_dir().join(format!("tensekai-observer-scope-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
        }
        let _cleanup = Cleanup(root.clone());
        for path in ["a/v2", "a/v3", "b", "www/api", "www/api2"] {
            fs::create_dir_all(root.join(path)).unwrap();
        }
        let put = |path: &str, value: &str| fs::write(root.join(path), value).unwrap();
        put("a/Madosho", "isekai=true\n[observer]\nextra_files=[\"www/api/index.php\"]");
        put("a/v2/Madosho", "isekai=false");
        put("a/v3/Madosho", "rewrite = \"local\"");
        put("b/Madosho", "isekai=true\n[observer]\nextra_files=[\"www/api2/index.php\"]");
        put("www/api/index.php", "old A");
        put("www/api2/index.php", "old B");
        let scope = File::open(&root).unwrap();
        let scan_app = |name: &str| scan(&scope, Path::new(name), &[], false, ||false).unwrap().0;
        let first = scan_app("a");
        let b = scan_app("b");
        put("a/v2/source.php", "changed Classic child");
        put("a/v2/Madosho", "isekai=true");
        put("www/react.html", "frontend changed");
        assert!(scan_app("a")==first && scan_app("b")==b);
        put("www/api/new-index.php", "new A");
        fs::rename(root.join("www/api/new-index.php"), root.join("www/api/index.php")).unwrap();
        assert!(scan_app("a")!=first && scan_app("b")==b);
        let after_replace = scan_app("a");
        fs::remove_file(root.join("www/api/index.php")).unwrap();
        assert!(scan_app("a")!=after_replace && scan_app("b")==b);
        put("www/api/index.php", "new A");
        let before_rewrite = scan_app("a");
        put("a/v3/source.php", "inside A");
        assert!(scan_app("a")!=before_rewrite);
        let generation=Arc::new(AtomicU64::new(0));
        let cache=Arc::new(crate::http_cache::Cache::new(4096,4,512));
        let _watcher=Watcher::start(root.join("a"),root.clone(),vec![],generation.clone(),cache,false).unwrap();
        put("a/v2/private.php", "nested");
        put("www/react.html", "another unrelated frontend update");
        thread::sleep(Duration::from_millis(1200));
        assert_eq!(generation.load(Ordering::Acquire),1);
        put("www/api/next.php","replacement through watcher");
        fs::rename(root.join("www/api/next.php"),root.join("www/api/index.php")).unwrap();
        let deadline=Instant::now()+Duration::from_secs(6);
        while generation.load(Ordering::Acquire)==1 {
            assert!(Instant::now()<deadline,"watcher missed explicit extra file");
            thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(generation.load(Ordering::Acquire),2);
    }
    #[test]
    fn discovery_crosses_classic_boundaries_without_parent_file_ownership(){
        let root=std::env::temp_dir().join(format!("tensekai-nested-discovery-{}",std::process::id()));
        fs::create_dir(&root).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup{fn drop(&mut self){let _=fs::remove_dir_all(&self.0);}}
        let _cleanup=Cleanup(root.clone());
        for dir in ["app/classic/deep/api","app/rewrite/child","app/nested/inner","app/plain"]{
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        let put=|path:&str,text:&str|fs::write(root.join(path),text).unwrap();
        put("app/Madosho","isekai=true");
        put("app/classic/Madosho","isekai=false");
        put("app/classic/deep/api/Madosho","isekai=true");
        put("app/rewrite/Madosho","rewrite = \"local\"");
        put("app/nested/Madosho","isekai=true");
        put("app/nested/inner/Madosho","isekai=true");
        std::os::unix::fs::symlink(root.join("app/nested"),root.join("app/alias")).unwrap();
        let scope=File::open(&root).unwrap();
        let names=discover_apps(&scope,Path::new("app"),&[],||false).unwrap();
        assert_eq!(names,["classic/deep/api","nested","nested/inner"].into_iter().map(PathBuf::from).collect::<std::collections::BTreeSet<_>>());
        let snapshot=||scan(&scope,Path::new("app"),&[],false,||false).unwrap().0;
        let before=snapshot();
        put("app/classic/deep/api/index.php","new child");
        put("app/nested/inner/index.php","new second child");
        assert!(before==snapshot(),"independent child writes must not change parent generation");
        put("app/rewrite/child/code.php","parent code");
        assert!(before!=snapshot(),"rewrite-only declaration remains part of parent");
    }
    #[test]
    fn madosho_not_public(){
        assert!(crate::routing::normalize("/nested/Madosho").is_none());
        assert!(crate::routing::normalize("/%4Dadosho").is_none());
    }
    #[test]
    fn exclusions_are_relative_and_cannot_hide_marker_or_index(){
        for p in ["../escape","/tmp","public",".phrunner-generation","public/index.php"]{
            assert!(validate_excludes(&[p.into()]).is_err(),"{p}");
        }
        assert!(validate_excludes(&default_excludes()).is_ok());
    }
}
