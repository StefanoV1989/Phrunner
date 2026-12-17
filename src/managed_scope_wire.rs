//! Sealed declaration of the supervisor's deployment identity. Receipt of
//! this draft is not permission to snapshot, execute code or change routing.
use std::{
    fs::File,
    io::{self,Read,Seek,Write},
    os::fd::{AsRawFd,FromRawFd,RawFd},
};
const MAGIC:&[u8;8]=b"TNSCOPE2";
const MAX_PAYLOAD:usize=32*1024;
const SEALS:libc::c_int=libc::F_SEAL_WRITE|libc::F_SEAL_GROW|libc::F_SEAL_SHRINK|libc::F_SEAL_SEAL;

#[allow(dead_code)]
pub fn seal(scope:[u8;32],manifest:&[u8])->io::Result<File>{
    if manifest.is_empty()||manifest.len()>MAX_PAYLOAD{return Err(io::Error::other("invalid scope payload size"))}
    let raw=unsafe{libc::memfd_create(c"tensekai-managed-scope".as_ptr(),libc::MFD_CLOEXEC|libc::MFD_ALLOW_SEALING)};
    if raw<0{return Err(io::Error::last_os_error())}
    let mut f=unsafe{File::from_raw_fd(raw)};
    f.write_all(MAGIC)?;
    f.write_all(&scope)?;
    f.write_all(manifest)?;
    if unsafe{libc::fcntl(f.as_raw_fd(),libc::F_ADD_SEALS,SEALS)}!=0{return Err(io::Error::last_os_error())}
    f.rewind()?;
    Ok(f)
}
pub struct Envelope{pub scope:[u8;32],pub manifest:String}
#[allow(dead_code)]
pub fn read(mut f:File)->io::Result<Envelope>{
    let seals=unsafe{libc::fcntl(f.as_raw_fd(),libc::F_GET_SEALS)};
    let size=f.metadata()?.len();
    if seals<0||seals&SEALS!=SEALS||size<=40||size>40+MAX_PAYLOAD as u64{
        return Err(io::Error::other("invalid sealed scope frame"))
    }
    f.rewind()?;
    let mut bytes=[0u8;40];f.read_exact(&mut bytes)?;
    if &bytes[..8]!=MAGIC{return Err(io::Error::other("unknown scope frame"))}
    let mut manifest=String::new();
    f.take(MAX_PAYLOAD as u64).read_to_string(&mut manifest)?;
    Ok(Envelope{scope:bytes[8..].try_into().unwrap(),manifest})
}

#[allow(dead_code)]
pub fn consume_inherited(value:&str,managed_handoff:RawFd)->io::Result<Envelope>{
    let fd:RawFd=value.parse().ok().filter(|n|*n>=3&&*n!=managed_handoff)
        .ok_or_else(||io::Error::other("invalid managed scope descriptor"))?;
    let seals=unsafe{libc::fcntl(fd,libc::F_GET_SEALS)};
    if seals<0||seals&SEALS!=SEALS||unsafe{libc::fcntl(fd,libc::F_SETFD,libc::FD_CLOEXEC)}!=0{
        return Err(io::Error::other("invalid managed scope descriptor"))
    }
    read(unsafe{File::from_raw_fd(fd)})
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn bounded_sealed_frame_roundtrips_and_refuses_mutation(){
        let f=seal([9;32],b"approved").unwrap();
        assert!(f.try_clone().unwrap().write_all(b"no").is_err());
        let dup=unsafe{libc::fcntl(f.as_raw_fd(),libc::F_DUPFD_CLOEXEC,10)};
        assert!(dup>=10);
        assert!(consume_inherited(&dup.to_string(),dup).is_err());
        let received=consume_inherited(&dup.to_string(),3).unwrap();
        assert_eq!(received.scope,[9;32]);
        assert_eq!(received.manifest,"approved");
        assert_eq!(read(f).unwrap().scope,[9;32]);
        assert!(seal([9;32],&vec![0;MAX_PAYLOAD+1]).is_err());
        assert!(read(File::open("/dev/null").unwrap()).is_err());
    }
}
