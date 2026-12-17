//! Single-use readiness frame on a private inherited Unix socket.
//! Both endpoints are owned by the CI launcher. This is not a production
//! identity protocol and cannot be supplied by HTTP or a site file.
use std::{
    io::{self, Read, Write},
    net::Shutdown,
    os::{fd::{AsRawFd, FromRawFd, OwnedFd, RawFd},unix::net::UnixStream},
    path::PathBuf,
    time::{Duration,Instant},
};

const MAGIC:&[u8;8]=b"TNSEAL02";
const FRAME:usize=86;
const TIME:Duration=Duration::from_secs(2);

fn bad(s:&'static str)->io::Error{io::Error::other(s)}

pub fn digest(value:&str)->Option<[u8;32]>{
    if value.len()!=64{return None}
    let mut out=[0u8;32];
    for (i,pair) in value.as_bytes().chunks_exact(2).enumerate(){
        out[i]=(((pair[0] as char).to_digit(16)?<<4)|(pair[1] as char).to_digit(16)?) as u8;
    }
    Some(out)
}

pub struct Ready {
    pub port:u16,
    pub generation:u64,
    pub scope:[u8;32],
    pub code:[u8;32],
    pub pid:u32,
}
impl Ready{
    pub fn bytes(&self)->[u8;FRAME]{
        let mut out=[0u8;FRAME];
        out[..8].copy_from_slice(MAGIC);
        out[8..10].copy_from_slice(&self.port.to_be_bytes());
        out[10..18].copy_from_slice(&self.generation.to_be_bytes());
        out[18..50].copy_from_slice(&self.scope);
        out[50..82].copy_from_slice(&self.code);
        out[82..86].copy_from_slice(&self.pid.to_be_bytes());
        out
    }
    fn parse(bytes:[u8;FRAME],private_only:bool)->io::Result<Self>{
        if &bytes[..8]!=MAGIC{return Err(bad("unknown readiness frame"))}
        let ready=Self{
            port:u16::from_be_bytes(bytes[8..10].try_into().unwrap()),
            generation:u64::from_be_bytes(bytes[10..18].try_into().unwrap()),
            scope:bytes[18..50].try_into().unwrap(),
            code:bytes[50..82].try_into().unwrap(),
            pid:u32::from_be_bytes(bytes[82..86].try_into().unwrap()),
        };
        if (ready.port==0)!=private_only||ready.generation==0||ready.pid==0||ready.pid>i32::MAX as u32{return Err(bad("invalid readiness scope"))}
        Ok(ready)
    }
    pub fn matches(&self, port:u16, generation:u64, scope:&[u8;32])->bool{
        self.port==port&&self.generation==generation&&&self.scope==scope
    }
}

pub fn inherited(value:&str)->io::Result<UnixStream>{
    let fd:RawFd=value.parse().ok().filter(|n|*n>=3).ok_or_else(||bad("invalid readiness descriptor"))?;
    for (option,expected) in [(libc::SO_DOMAIN,libc::AF_UNIX),(libc::SO_TYPE,libc::SOCK_STREAM)]{
        let mut actual:libc::c_int=0;
        let mut size=std::mem::size_of_val(&actual) as libc::socklen_t;
        if unsafe{libc::getsockopt(fd,libc::SOL_SOCKET,option,(&mut actual as *mut libc::c_int).cast(),&mut size)}!=0||actual!=expected{
            return Err(bad("readiness channel must be an inherited Unix stream"))
        }
    }
    if unsafe{libc::fcntl(fd,libc::F_SETFD,libc::FD_CLOEXEC)}!=0{return Err(io::Error::last_os_error())}
    let socket=unsafe{UnixStream::from_raw_fd(fd)};
    socket.peer_addr()?;
    Ok(socket)
}

pub fn read(socket:UnixStream)->io::Result<Ready>{read_mode(socket,false)}
pub fn read_private(socket:UnixStream)->io::Result<Ready>{read_mode(socket,true)}
fn read_mode(mut socket:UnixStream,private_only:bool)->io::Result<Ready>{
    let mut bytes=[0;FRAME+1];
    let deadline=Instant::now()+TIME;
    let mut used=0;
    loop{
        let time=deadline.saturating_duration_since(Instant::now());
        if time.is_zero(){return Err(io::ErrorKind::TimedOut.into())}
        socket.set_read_timeout(Some(time))?;
        match socket.read(&mut bytes[used..]){
            Ok(0) if used==FRAME=>return Ready::parse(bytes[..FRAME].try_into().unwrap(),private_only),
            Ok(0)=>return Err(bad("truncated readiness frame")),
            Ok(n)=>{used+=n;if used>FRAME{return Err(bad("oversized readiness frame"))}}
            Err(e) if e.kind()==io::ErrorKind::Interrupted=>{},
            Err(e)=>return Err(e),
        }
    }
}

/// Identity of a child selected by the launcher, never learned from the
/// readiness bytes. This must be a fresh connection made by that child:
/// SO_PEERCRED on a socketpair would identify the pair's creator instead.
#[derive(Clone, Copy)]
pub struct ExpectedOwner {
    pub pid: u32,
    pub uid: u32,
    pub gid: u32,
    pub port: u16,
    pub generation: u64,
    pub scope: [u8; 32],
    pub code: [u8; 32],
}

pub fn require_owner_peer(socket: &UnixStream, expected: &ExpectedOwner) -> io::Result<()> {
    let mut peer: libc::ucred = unsafe { std::mem::zeroed() };
    let mut len = std::mem::size_of::<libc::ucred>() as libc::socklen_t;
    let result = unsafe {
        libc::getsockopt(socket.as_raw_fd(), libc::SOL_SOCKET, libc::SO_PEERCRED,
            (&mut peer as *mut libc::ucred).cast(), &mut len)
    };
    if result != 0 {
        return Err(io::Error::last_os_error());
    }
    if len as usize != std::mem::size_of::<libc::ucred>()
        || peer.pid <= 0 || peer.pid as u32 != expected.pid
        || peer.uid != expected.uid || peer.gid != expected.gid
    {
        return Err(bad("readiness sender is not the launched owner"));
    }
    Ok(())
}

pub fn read_from_owner(socket: UnixStream, expected: &ExpectedOwner) -> io::Result<Ready> {
    require_owner_peer(&socket,expected)?;
    let receipt = if expected.port==0{read_private(socket)?}else{read(socket)?};
    if receipt.pid != expected.pid || receipt.code != expected.code
        || !receipt.matches(expected.port, expected.generation, &expected.scope)
    {
        return Err(bad("readiness receipt does not match launch"));
    }
    Ok(receipt)
}


/// A launcher pins the child before waiting for its readiness. Keeping the
/// pidfd alive prevents reusing a recycled PID as proof of a live owner.
pub struct PinnedOwner {
    expected: ExpectedOwner,
    life: OwnedFd,
    socket: PathBuf,
}

impl PinnedOwner {
    pub fn pin(expected: ExpectedOwner, socket: PathBuf) -> io::Result<Self> {
        let pid = i32::try_from(expected.pid).ok().filter(|pid| *pid > 0)
            .ok_or_else(|| bad("invalid launched owner PID"))?;
        let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, pid, 0) };
        if fd < 0 { return Err(io::Error::last_os_error()); }
        let life = unsafe { OwnedFd::from_raw_fd(fd as RawFd) };
        Ok(Self { expected, life, socket })
    }

    fn require_live(&self) -> io::Result<()> {
        let mut poll = libc::pollfd { fd: self.life.as_raw_fd(), events: libc::POLLIN, revents: 0 };
        if unsafe { libc::poll(&mut poll, 1, 0) } != 0 {
            return Err(bad("native owner is no longer live"));
        }
        Ok(())
    }

    pub fn attest(self, receipt: UnixStream) -> io::Result<AttestedOwner> {
        self.require_live()?;
        let receipt = read_from_owner(receipt, &self.expected)?;
        self.require_live()?;
        Ok(AttestedOwner(self, receipt))
    }
}

/// Unlike a pending offer or a raw socket path, this value proves that a
/// specific live child returned the expected generation-bound receipt.
pub struct AttestedOwner(PinnedOwner, Ready);

impl AttestedOwner {
    // Relay the original worker receipt to the separate CI gateway.
    pub fn receipt(&self) -> &Ready { &self.1 }

    pub fn connect(&self) -> io::Result<UnixStream> {
        self.0.require_live()?;
        let stream = UnixStream::connect(&self.0.socket)?;
        require_owner_peer(&stream, &self.0.expected)?;
        self.0.require_live()?;
        Ok(stream)
    }
}

pub fn write(mut socket:UnixStream,ready:&Ready)->io::Result<()>{
    socket.set_write_timeout(Some(TIME))?;
    socket.write_all(&ready.bytes())?;
    socket.shutdown(Shutdown::Write)
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn single_frame_is_bound_to_scope_listener_and_generation(){
        let (send,recv)=UnixStream::pair().unwrap();
        let r=Ready{port:8090,generation:1,scope:[1;32],code:[2;32],pid:1234};
        write(send,&r).unwrap();
        let received=read(recv).unwrap();
        assert!(received.matches(8090,1,&[1;32]));
        assert!(!received.matches(8091,1,&[1;32]));
        assert!(!received.matches(8090,2,&[1;32]));
        assert!(!received.matches(8090,1,&[3;32]));
        assert_eq!(received.code,[2;32]);
        for bad in [r.bytes()[..5].to_vec(),[r.bytes().as_slice(),&[0]].concat()]{
            let (mut send,recv)=UnixStream::pair().unwrap();
            send.write_all(&bad).unwrap();
            send.shutdown(Shutdown::Write).unwrap();
            assert!(read(recv).is_err());
        }
    }

    #[test]
    fn owner_identity_is_checked_before_read_and_frame_must_match_launch() {
        let expected = ExpectedOwner {
            pid: std::process::id(),
            uid: unsafe { libc::geteuid() },
            gid: unsafe { libc::getegid() },
            port: 8123,
            generation: 7,
            scope: [5; 32],
            code: [6; 32],
        };
        // Self-pair here tests a known kernel identity; real child acceptance
        // uses a fresh Unix connection as exercised in the native fixture.
        let (_peer, reader) = UnixStream::pair().unwrap();
        let wrong = ExpectedOwner { pid: 0, ..expected };
        assert_eq!(read_from_owner(reader, &wrong).err().unwrap().to_string(),
                   "readiness sender is not the launched owner");
        for changed in [false, true] {
            let (sender, reader) = UnixStream::pair().unwrap();
            let frame = Ready {
                pid: expected.pid,
                port: expected.port,
                generation: expected.generation,
                scope: expected.scope,
                code: if changed { [7; 32] } else { expected.code },
            };
            write(sender, &frame).unwrap();
            assert_eq!(read_from_owner(reader, &expected).is_ok(), !changed);
        }
    }
    #[test]
    fn private_receipt_cannot_be_used_as_a_tcp_receipt(){
        for private in [false,true]{
            let (sender,reader)=UnixStream::pair().unwrap();
            write(sender,&Ready{port:0,generation:1,scope:[1;32],code:[2;32],pid:std::process::id()}).unwrap();
            let received=if private{read_private(reader)}else{read(reader)};
            assert_eq!(received.is_ok(),private);
        }
        let (sender,reader)=UnixStream::pair().unwrap();
        write(sender,&Ready{port:8080,generation:1,scope:[1;32],code:[2;32],pid:std::process::id()}).unwrap();
        assert!(read_private(reader).is_err());
    }

}
