//! Observe an administrator-published, immutable worker config revision.
//! No recursive scanning, and no file checks in HTTP request handling.
use serde::Deserialize;
use std::{ffi::CString,fs::{self,File,OpenOptions},io::{self,Read},os::{fd::{FromRawFd,AsRawFd},unix::{ffi::OsStrExt,fs::{MetadataExt,OpenOptionsExt}}},path::{Path,PathBuf},time::{Duration,Instant}};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeployConfig{
    pub marker:PathBuf,
    pub generation_memory_mib:u64,
    pub generation_pids_max:u64,
}
fn invalid(s:&str)->io::Error{io::Error::new(io::ErrorKind::InvalidInput,s)}
pub fn check_dir(dir:&Path)->io::Result<()>{
    for p in dir.ancestors(){
        let m=fs::symlink_metadata(p)?;
        if !m.is_dir()||m.uid()!=0||m.mode()&0o022!=0{return Err(invalid("deploy directory must be protected and root owned"))}
    }
    Ok(())
}
fn revision(marker:&Path)->io::Result<PathBuf>{
    let mut f=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(marker)?;
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=0||m.mode()&0o077!=0||m.len()>256{return Err(invalid("invalid private deploy marker"))}
    let mut s=String::new();
    (&mut f).take(257).read_to_string(&mut s)?;
    let name=s.trim();
    if name.len()>128||!name.ends_with(".toml")||name.starts_with('.')||
        !name.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'-'|b'_'|b'.')){
        return Err(invalid("marker must name a local immutable revision TOML"))
    }
    Ok(marker.parent().ok_or_else(||invalid("missing deploy parent"))?.join(name))
}
pub struct Observer{marker:PathBuf,fd:File,last:Option<PathBuf>,last_check:Instant,invalid:bool}
impl Observer{
    pub fn new(marker:PathBuf)->io::Result<(Self,PathBuf)>{
        let dir=marker.parent().ok_or_else(||invalid("missing deploy directory"))?;
        check_dir(dir)?;
        let raw=unsafe{libc::inotify_init1(libc::IN_NONBLOCK|libc::IN_CLOEXEC)};
        if raw<0{return Err(io::Error::last_os_error())}
        let fd=unsafe{File::from_raw_fd(raw)};
        let path=CString::new(dir.as_os_str().as_bytes()).map_err(|_|invalid("invalid deploy directory"))?;
        let mask=libc::IN_CLOSE_WRITE|libc::IN_MOVED_TO|libc::IN_DELETE|libc::IN_ATTRIB|libc::IN_CREATE|libc::IN_MOVE_SELF|libc::IN_DELETE_SELF;
        if unsafe{libc::inotify_add_watch(fd.as_raw_fd(),path.as_ptr(),mask)}<0{return Err(io::Error::last_os_error())}
        let initial=revision(&marker)?;
        Ok((Self{marker,fd,last:Some(initial.clone()),last_check:Instant::now(),invalid:false},initial))
    }
    pub fn changed(&mut self)->Option<PathBuf>{
        // Coalesce bursts; periodic bounded reconciliation also handles lost
        // inotify events. A marker names an immutable revision; retry by
        // publishing a new revision name, never by modifying a failed one.
        let mut buf=[0u8;8192];
        let dirty=match self.fd.read(&mut buf){Ok(n)=>n>0,Err(e)=>e.kind()!=io::ErrorKind::WouldBlock};
        if !dirty&&self.last_check.elapsed()<Duration::from_secs(5){return None}
        self.last_check=Instant::now();
        match revision(&self.marker){
            Ok(path)=>{
                self.invalid=false;
                if self.last.as_ref()==Some(&path){return None}
                self.last=Some(path.clone());Some(path)
            }
            Err(e)=>{
                if !self.invalid{eprintln!("PHRUNNER_DEPLOY_MARKER_INVALID: {e}");self.invalid=true;}
                None
            }
        }
    }
}
