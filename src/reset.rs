//! Request the same observer transition from an exact writable Madosho root.
//! No daemon privilege, global signal, tenant path argument or code mutation.
use std::{fs::{self,File},io::{self,Read},os::{fd::{AsRawFd,FromRawFd},unix::fs::MetadataExt}};
fn invalid(s:&str)->io::Error{io::Error::other(s)}
fn same(a:&fs::Metadata,b:&fs::Metadata)->bool{
    a.dev()==b.dev()&&a.ino()==b.ino()&&a.uid()==b.uid()&&a.nlink()==b.nlink()&&a.mode()==b.mode()&&a.is_file()&&b.is_file()
}
pub(crate) fn run(args:&[String])->io::Result<()>{
    if !args.is_empty(){return Err(invalid("usage: tensekai reset (from the application Madosho root)"))}
    let uid=unsafe{libc::geteuid()};
    let dir=File::open(".")?;
    if uid==0||dir.metadata()?.uid()!=uid{return Err(invalid("run reset as the incoming application source owner, not root or a satellite release owner"))}
    let name=c"Madosho";
    let fd=unsafe{libc::openat(dir.as_raw_fd(),name.as_ptr(),libc::O_RDONLY|libc::O_NOFOLLOW|libc::O_NONBLOCK|libc::O_CLOEXEC)};
    if fd<0{return Err(io::Error::last_os_error())}
    let mut file=unsafe{File::from_raw_fd(fd)};
    let before=file.metadata()?;
    if !before.is_file()||before.uid()!=uid||before.nlink()!=1||before.mode()&0o200==0||before.mode()&0o6002!=0||before.len()>65536{
        return Err(invalid("reset requires a regular writable owner Madosho"))
    }
    let mut contents=String::new();(&mut file).take(65537).read_to_string(&mut contents)?;
    let path=format!("/proc/self/fd/{}/Madosho",dir.as_raw_fd());
    let after=fs::symlink_metadata(&path)?;
    if contents.len()>65536||!same(&before,&after)||before.len()!=after.len()||
        before.mtime()!=after.mtime()||before.mtime_nsec()!=after.mtime_nsec()||
        before.ctime()!=after.ctime()||before.ctime_nsec()!=after.ctime_nsec()||
        crate::observer_scope::parse(&contents)?.isekai!=Some(true){
        return Err(invalid("reset requires a stable explicit isekai=true Madosho"))
    }
    // Linux emits IN_MODIFY for an mtime-only update. Supply the current atime
    // explicitly so the timestamp pair produces IN_ATTRIB, which both observers
    // already watch, without changing the declaration or accepting partial writes.
    let meta=file.metadata()?;
    let times=[libc::timespec{tv_sec:meta.atime() as _,tv_nsec:meta.atime_nsec() as _},
        libc::timespec{tv_sec:0,tv_nsec:libc::UTIME_NOW as _}];
    if unsafe{libc::futimens(file.as_raw_fd(),times.as_ptr())}!=0{return Err(io::Error::last_os_error())}
    if !same(&before,&fs::symlink_metadata(&path)?){return Err(invalid("Madosho replaced during reset request"))}
    println!("TENSEKAI_RESET_REQUESTED: observer notified; activation is confirmed by deployment logs, not this command");
    Ok(())
}
