//! Private, versioned, bounded descriptor RPC. No public socket or path lookup.
//! A single caller serializes exchanges on each inherited stream.
use serde::{Deserialize,Serialize,de::DeserializeOwned};
use std::{io::{self,Read,Write},net::IpAddr,os::{fd::{AsRawFd,FromRawFd,OwnedFd,RawFd},unix::net::UnixStream}};
const MAX:usize=16*1024;
const TAG:u8=1;
fn invalid()->io::Error{io::Error::new(io::ErrorKind::InvalidData,"invalid download broker frame")}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Proof{pub credential:Option<String>,pub ip:Option<IpAddr>}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FileInfo{pub filename:String,pub len:u64,pub dev:u64,pub ino:u64,pub mtime:i64,pub mtime_ns:i64,pub ctime:i64,pub ctime_ns:i64,pub links:u64}
#[derive(Debug,Serialize,Deserialize)]
#[serde(tag="op",rename_all="snake_case",deny_unknown_fields)]
pub enum Request{
    Issue{filename:String,ttl:u32,count:u16,resume:bool,proof:Proof},
    Inspect{token:String,proof:Proof},
    Acquire{token:String,proof:Proof,start:u64,end:u64},
    Live{lease:u64},
    Finish{lease:u64,emitted:u64},
    Revoke{token:String},
}
#[derive(Debug,Serialize,Deserialize)]
#[serde(tag="result",rename_all="snake_case",deny_unknown_fields)]
pub enum Response{
    Issued{token:String},
    File{info:FileInfo},
    Acquired{lease:u64},
    Live{live:bool},
    Finished{consumed:bool},
    Revoked{revoked:bool},
    Error{code:Code}
}
#[derive(Clone,Copy,Debug,PartialEq,Eq,Serialize,Deserialize)]
#[serde(rename_all="snake_case")]
pub enum Code{Invalid,Unavailable,Busy,Capacity,Entropy}
pub fn send<T:Serialize>(socket:&UnixStream,value:&T,fd:Option<RawFd>)->io::Result<()>{
    let data=serde_json::to_vec(value).map_err(|_|invalid())?;
    if data.is_empty()||data.len()>MAX{return Err(invalid())}
    let mut tag=[TAG];let mut iov=libc::iovec{iov_base:tag.as_mut_ptr().cast(),iov_len:1};
    let mut control=[0usize;8];let mut msg:libc::msghdr=unsafe{std::mem::zeroed()};
    msg.msg_iov=&mut iov;msg.msg_iovlen=1;
    if let Some(fd)=fd{unsafe{
        msg.msg_control=control.as_mut_ptr().cast();msg.msg_controllen=libc::CMSG_SPACE(std::mem::size_of::<RawFd>() as u32) as usize;
        let c=libc::CMSG_FIRSTHDR(&msg);
        (*c).cmsg_level=libc::SOL_SOCKET;(*c).cmsg_type=libc::SCM_RIGHTS;
        (*c).cmsg_len=libc::CMSG_LEN(std::mem::size_of::<RawFd>() as u32) as usize;
        std::ptr::write_unaligned(libc::CMSG_DATA(c).cast::<RawFd>(),fd);
    }}
    let n=unsafe{libc::sendmsg(socket.as_raw_fd(),&msg,libc::MSG_NOSIGNAL)};
    if n<0{return Err(io::Error::last_os_error())}
    if n!=1{return Err(invalid())}
    let mut s=socket;
    s.write_all(&(data.len() as u32).to_be_bytes())?;s.write_all(&data)
}
pub fn receive<T:DeserializeOwned>(socket:&UnixStream)->io::Result<Option<(T,Option<OwnedFd>)>>{
    let mut tag=[0u8];let mut iov=libc::iovec{iov_base:tag.as_mut_ptr().cast(),iov_len:1};
    let mut control=[0usize;16];let mut msg:libc::msghdr=unsafe{std::mem::zeroed()};
    msg.msg_iov=&mut iov;msg.msg_iovlen=1;msg.msg_control=control.as_mut_ptr().cast();msg.msg_controllen=std::mem::size_of_val(&control);
    let mut received=None;let mut bad=false;
    unsafe{
        let n=libc::recvmsg(socket.as_raw_fd(),&mut msg,libc::MSG_CMSG_CLOEXEC);
        if n<0{return Err(io::Error::last_os_error())}
        if n==0{return Ok(None)}
        if n!=1||tag[0]!=TAG||msg.msg_flags&(libc::MSG_TRUNC|libc::MSG_CTRUNC)!=0{bad=true}
        let mut c=libc::CMSG_FIRSTHDR(&msg);
        while !c.is_null(){
            let h=&*c;let base=libc::CMSG_LEN(0) as usize;
            if h.cmsg_len<base{bad=true;break}
            if h.cmsg_level==libc::SOL_SOCKET&&h.cmsg_type==libc::SCM_RIGHTS{
                let size=h.cmsg_len-base;
                if size%std::mem::size_of::<RawFd>()!=0{bad=true}
                for i in 0..size/std::mem::size_of::<RawFd>(){
                    let fd=OwnedFd::from_raw_fd(std::ptr::read_unaligned(libc::CMSG_DATA(c).cast::<RawFd>().add(i)));
                    if received.is_some(){bad=true;drop(fd)}else{received=Some(fd)}
                }
            }else{bad=true}
            c=libc::CMSG_NXTHDR(&msg,c);
        }
    }
    if bad{return Err(invalid())}
    // A stalled frame must not occupy a broker forever. Idle tag waiting may
    // remain blocking, but once it arrives the remaining frame is bounded.
    let previous=socket.read_timeout()?;
    socket.set_read_timeout(Some(std::time::Duration::from_secs(2)))?;
    let result=(||{
        let mut s=socket;let mut len=[0u8;4];s.read_exact(&mut len)?;
        let len=u32::from_be_bytes(len) as usize;if len==0||len>MAX{return Err(invalid())}
        let mut data=vec![0;len];s.read_exact(&mut data)?;
        let value=serde_json::from_slice(&data).map_err(|_|invalid())?;
        Ok(Some((value,received)))
    })();
    socket.set_read_timeout(previous)?;
    result
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn descriptor_roundtrip_and_cloexec(){
        let (a,b)=UnixStream::pair().unwrap();let f=std::fs::File::open("/dev/null").unwrap();
        send(&a,&Request::Live{lease:7},Some(f.as_raw_fd())).unwrap();
        let (r,fd)=receive::<Request>(&b).unwrap().unwrap();
        assert!(matches!(r,Request::Live{lease:7}));
        let fd=fd.unwrap();assert_ne!(unsafe{libc::fcntl(fd.as_raw_fd(),libc::F_GETFD)}&libc::FD_CLOEXEC,0);
        send(&b,&Response::Live{live:true},None).unwrap();
        let (r,fd)=receive::<Response>(&a).unwrap().unwrap();assert!(fd.is_none());assert!(matches!(r,Response::Live{live:true}));
    }
    #[test]fn bad_frame_rejected(){
        let (mut a,b)=UnixStream::pair().unwrap();a.write_all(&[TAG,0,1,0,0]).unwrap();
        assert!(receive::<Request>(&b).is_err());
    }
}
