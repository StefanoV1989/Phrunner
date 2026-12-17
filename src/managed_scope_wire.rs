//! Sealed declaration of the supervisor's deployment identity. Receipt of
//! this draft is not permission to snapshot, execute code or change routing.
use std::{
    fs::File,
    io::{self,Read,Seek,Write},
    os::fd::{AsRawFd,FromRawFd,RawFd},
};
const MAGIC:&[u8;8]=b"TNSCOPE1";
const SEALS:libc::c_int=libc::F_SEAL_WRITE|libc::F_SEAL_GROW|libc::F_SEAL_SHRINK|libc::F_SEAL_SEAL;

#[allow(dead_code)]
pub fn seal(scope:[u8;32])->io::Result<File>{
    let raw=unsafe{libc::memfd_create(c"tensekai-managed-scope".as_ptr(),libc::MFD_CLOEXEC|libc::MFD_ALLOW_SEALING)};
    if raw<0{return Err(io::Error::last_os_error())}
    let mut f=unsafe{File::from_raw_fd(raw)};
    f.write_all(MAGIC)?;
    f.write_all(&scope)?;
    if unsafe{libc::fcntl(f.as_raw_fd(),libc::F_ADD_SEALS,SEALS)}!=0{return Err(io::Error::last_os_error())}
    f.rewind()?;
    Ok(f)
}
#[allow(dead_code)]
pub fn read(mut f:File)->io::Result<[u8;32]>{
    let seals=unsafe{libc::fcntl(f.as_raw_fd(),libc::F_GET_SEALS)};
    if seals<0||seals&SEALS!=SEALS||f.metadata()?.len()!=40{
        return Err(io::Error::other("invalid sealed scope frame"))
    }
    f.rewind()?;
    let mut bytes=[0u8;40];f.read_exact(&mut bytes)?;
    if &bytes[..8]!=MAGIC{return Err(io::Error::other("unknown scope frame"))}
    Ok(bytes[8..].try_into().unwrap())
}

#[allow(dead_code)]
pub fn consume_inherited(value:&str,managed_handoff:RawFd)->io::Result<[u8;32]>{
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
        let f=seal([9;32]).unwrap();
        assert!(f.try_clone().unwrap().write_all(b"no").is_err());
        let dup=unsafe{libc::fcntl(f.as_raw_fd(),libc::F_DUPFD_CLOEXEC,10)};
        assert!(dup>=10);
        assert!(consume_inherited(&dup.to_string(),dup).is_err());
        assert_eq!(consume_inherited(&dup.to_string(),3).unwrap(),[9;32]);
        assert_eq!(read(f).unwrap(),[9;32]);
        assert!(read(File::open("/dev/null").unwrap()).is_err());
    }
}
