//! One bounded proposal on a per-launch private datagram socket. Accepting
//! the frame authenticates its correlation to this launch, not the PHP
//! semantics, worker readiness or permission to route live traffic.
use sha2::{Digest,Sha256};
use std::{
    fs::File,
    io::{self, Write},
    os::{
        fd::{AsRawFd, FromRawFd, RawFd},
        unix::{fs::FileExt, net::UnixDatagram},
    },
    time::Duration,
};
const TAG:&[u8;8]=b"TNSPLAN1";
const HEADER:usize=8+32+32+2;
const TRAILER:usize=32;
const MAX:usize=4096;
const SEALS: libc::c_int =
    libc::F_SEAL_WRITE | libc::F_SEAL_GROW | libc::F_SEAL_SHRINK | libc::F_SEAL_SEAL;

fn bad()->io::Error{io::Error::other("invalid managed plan offer")}

pub(crate) struct Offer{
    pub(crate) scope:[u8;32],
    pub(crate) source:[u8;32],
    pub(crate) plan:Vec<u8>,
}
impl Offer{
    #[allow(dead_code)]
    fn encode(&self)->io::Result<Vec<u8>>{
        if self.plan.is_empty()||self.plan.len()>MAX{return Err(bad())}
        let mut out=Vec::with_capacity(HEADER+self.plan.len()+TRAILER);
        out.extend_from_slice(TAG);
        out.extend_from_slice(&self.scope);
        out.extend_from_slice(&self.source);
        out.extend_from_slice(&(self.plan.len() as u16).to_be_bytes());
        out.extend_from_slice(&self.plan);
        let hash=Sha256::digest(&out);
        out.extend_from_slice(&hash);
        Ok(out)
    }

    #[allow(dead_code)]
    fn read(packet:&[u8],scope:[u8;32],source:[u8;32])->io::Result<Self>{
        if packet.len()<HEADER+TRAILER+1||packet.len()>HEADER+TRAILER+MAX||
            &packet[..8]!=TAG||packet[8..40]!=scope||packet[40..72]!=source{
            return Err(bad())
        }
        let size=u16::from_be_bytes(packet[72..74].try_into().unwrap()) as usize;
        let end=HEADER+size;
        if size==0||size>MAX||packet.len()!=end+TRAILER||Sha256::digest(&packet[..end]).as_slice()!=&packet[end..]{
            return Err(bad())
        }
        Ok(Self{scope,source,plan:packet[HEADER..end].to_vec()})
    }

    /// Re-encode on the supervisor side. This is owner input, not a receipt.
    #[allow(dead_code)]
    pub(crate) fn seal_for_owner(&self) -> io::Result<File> {
        let bytes = self.encode()?;
        let fd = unsafe {
            libc::memfd_create(
                c"tensekai-owner-input".as_ptr(),
                libc::MFD_CLOEXEC | libc::MFD_ALLOW_SEALING,
            )
        };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        let mut file = unsafe { File::from_raw_fd(fd) };
        file.write_all(&bytes)?;
        if unsafe { libc::fcntl(file.as_raw_fd(), libc::F_ADD_SEALS, SEALS) } < 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(file)
    }

    /// The owner must get its expected identity from the launch, not the input.
    /// Positional reads avoid sharing offset state with the supervisor.
    #[allow(dead_code)]
    pub(crate) fn read_owner_input(
        file: &File,
        scope: [u8; 32],
        source: [u8; 32],
    ) -> io::Result<Self> {
        let seals = unsafe { libc::fcntl(file.as_raw_fd(), libc::F_GET_SEALS) };
        if seals < 0 || seals & SEALS != SEALS {
            return Err(bad());
        }
        let metadata = file.metadata()?;
        if !metadata.is_file() || !((HEADER + TRAILER + 1) as u64..=(HEADER + MAX + TRAILER) as u64)
            .contains(&metadata.len())
        {
            return Err(bad());
        }
        let mut packet = [0u8; HEADER + MAX + TRAILER];
        let bytes = &mut packet[..metadata.len() as usize];
        file.read_exact_at(bytes, 0)?;
        Self::read(bytes, scope, source)
    }

    #[allow(dead_code)]
    pub(crate) fn send(&self,channel:UnixDatagram)->io::Result<()>{
        let packet=self.encode()?;
        channel.set_write_timeout(Some(Duration::from_millis(250)))?;
        if channel.send(&packet)?!=packet.len(){return Err(bad())}
        Ok(())
    }
    #[allow(dead_code)]
    pub(crate) fn receive(channel:UnixDatagram,scope:[u8;32],source:[u8;32])->io::Result<Self>{
        channel.set_read_timeout(Some(Duration::from_secs(4)))?;
        let mut bytes=[0u8;HEADER+MAX+TRAILER+1];
        let n=channel.recv(&mut bytes)?;
        Self::read(&bytes[..n],scope,source)
    }
}
#[allow(dead_code)]
pub(crate) fn inherited(value:&str,reserved:&[RawFd])->io::Result<UnixDatagram>{
    let fd=value.parse::<RawFd>().ok().filter(|n|*n>=3&&!reserved.contains(n)).ok_or_else(bad)?;
    for (name,want) in [(libc::SO_DOMAIN,libc::AF_UNIX),(libc::SO_TYPE,libc::SOCK_DGRAM)]{
        let mut got:libc::c_int=0;
        let mut size=std::mem::size_of_val(&got) as libc::socklen_t;
        let ret=unsafe{libc::getsockopt(fd,libc::SOL_SOCKET,name,(&mut got as *mut libc::c_int).cast(),&mut size)};
        if ret!=0||got!=want{return Err(bad())}
    }
    if unsafe{libc::fcntl(fd,libc::F_SETFD,libc::FD_CLOEXEC)}!=0{return Err(io::Error::last_os_error())}
    let channel=unsafe{UnixDatagram::from_raw_fd(fd)};
    channel.peer_addr()?;
    Ok(channel)
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn proposal_cannot_move_between_launch_or_source_scopes(){
        let offer=Offer{scope:[1;32],source:[2;32],plan:b"literal".to_vec()};
        let packet=offer.encode().unwrap();
        assert!(Offer::read(&packet,[3;32],[2;32]).is_err());
        assert!(Offer::read(&packet,[1;32],[3;32]).is_err());
        assert!(Offer::read(&packet[..packet.len()-1],[1;32],[2;32]).is_err());
        let mut corrupt=packet.clone();corrupt[HEADER]^=1;
        assert!(Offer::read(&corrupt,[1;32],[2;32]).is_err());
        let (parent,child)=UnixDatagram::pair().unwrap();
        offer.send(child).unwrap();
        assert_eq!(Offer::receive(parent,[1;32],[2;32]).unwrap().plan,b"literal");
    }

    #[test]
    fn owner_input_is_immutable_and_requires_expected_launch() {
        let (parent, child) = UnixDatagram::pair().unwrap();
        Offer { scope: [4;32], source: [5;32], plan: b"[1,true]".to_vec() }
            .send(child).unwrap();
        let input = Offer::receive(parent, [4;32], [5;32]).unwrap().seal_for_owner().unwrap();
        assert_ne!(unsafe { libc::fcntl(input.as_raw_fd(), libc::F_GETFD) } & libc::FD_CLOEXEC, 0);
        assert!(input.try_clone().unwrap().write_all(b"mutation").is_err());
        assert!(input.set_len(0).is_err());
        let copy = input.try_clone().unwrap();
        for f in [&input, &copy] {
            assert_eq!(Offer::read_owner_input(f, [4;32], [5;32]).unwrap().plan, b"[1,true]");
            assert!(Offer::read_owner_input(f, [6;32], [5;32]).is_err());
            assert!(Offer::read_owner_input(f, [4;32], [6;32]).is_err());
        }
        assert!(Offer::read_owner_input(&File::open("/dev/null").unwrap(), [4;32], [5;32]).is_err());
        let fd = unsafe {
            libc::memfd_create(c"unsealed-owner-test".as_ptr(), libc::MFD_CLOEXEC|libc::MFD_ALLOW_SEALING)
        };
        assert!(fd >= 0);
        let mut mutable = unsafe { File::from_raw_fd(fd) };
        let frame = Offer::read_owner_input(&input, [4;32], [5;32]).unwrap().encode().unwrap();
        mutable.write_all(&frame).unwrap();
        assert!(Offer::read_owner_input(&mutable, [4;32], [5;32]).is_err());
        assert_eq!(unsafe { libc::fcntl(fd, libc::F_ADD_SEALS, libc::F_SEAL_WRITE) }, 0);
        assert!(Offer::read_owner_input(&mutable, [4;32], [5;32]).is_err());
    }

    // Launch-bound harness, not native Zend readiness. This runs in a fresh
    // test executable and exercises descriptor inheritance independently.
    fn fixture_receipt(offer: &Offer) -> [u8; 32] {
        let mut hash = Sha256::new();
        hash.update(b"tensekai-owner-process-fixture-v1");
        hash.update(std::process::id().to_be_bytes());
        hash.update(offer.encode().unwrap());
        hash.finalize().into()
    }

    #[test]
    fn owner_process_fixture_child() {
        use std::io::Write;
        use std::os::unix::net::UnixStream;
        let Ok(mode) = std::env::var("TENSEKAI_OWNER_TEST_MODE") else { return };
        let parse = |name: &str| std::env::var(name).unwrap().parse::<RawFd>().unwrap();
        let input_fd = parse("TENSEKAI_OWNER_TEST_INPUT");
        let reply_fd = parse("TENSEKAI_OWNER_TEST_REPLY");
        assert!(input_fd >= 3 && reply_fd >= 3 && input_fd != reply_fd);
        let input = unsafe { File::from_raw_fd(input_fd) };
        let mut reply = unsafe { UnixStream::from_raw_fd(reply_fd) };
        let scope = if mode == "wrong-scope" { [9; 32] } else { [4; 32] };
        let offer = Offer::read_owner_input(&input, scope, [5; 32]);
        if mode == "wrong-scope" {
            assert!(offer.is_err());
            return;
        }
        let offer = offer.unwrap();
        assert_eq!(offer.plan, b"[1,true]");
        if mode != "silent" {
            reply.write_all(&fixture_receipt(&offer)).unwrap();
        }
    }

    #[test]
    fn sealed_input_does_not_substitute_for_child_receipt() {
        use std::{io::Read, os::unix::{net::UnixStream, process::CommandExt}, process::Command};
        let offer = Offer { scope: [4; 32], source: [5; 32], plan: b"[1,true]".to_vec() };
        let input = offer.seal_for_owner().unwrap();
        for mode in ["matching", "silent", "wrong-scope"] {
            let (reader, writer) = UnixStream::pair().unwrap();
            reader.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
            let input_fd = input.as_raw_fd();
            let writer_fd = writer.as_raw_fd();
            let mut cmd = Command::new(std::env::current_exe().unwrap());
            cmd.env_clear()
                .args(["--exact", "managed_plan_wire::tests::owner_process_fixture_child"])
                .env("TENSEKAI_OWNER_TEST_MODE", mode)
                .env("TENSEKAI_OWNER_TEST_INPUT", input_fd.to_string())
                .env("TENSEKAI_OWNER_TEST_REPLY", writer_fd.to_string());
            // Only the child receives the two handles across exec.
            unsafe {
                cmd.pre_exec(move || {
                    for fd in [input_fd, writer_fd] {
                        if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                            return Err(io::Error::last_os_error());
                        }
                    }
                    Ok(())
                });
            }
            let mut child = cmd.spawn().unwrap();
            drop(writer);
            let mut bytes = Vec::new();
            let read = reader.take(33).read_to_end(&mut bytes);
            if read.is_err() {
                let _ = child.kill();
            }
            assert!(child.wait().unwrap().success(), "{mode}");
            read.unwrap();
            if mode == "matching" {
                let mut expected = Sha256::new();
                expected.update(b"tensekai-owner-process-fixture-v1");
                expected.update(child.id().to_be_bytes());
                expected.update(offer.encode().unwrap());
                assert_eq!(bytes.as_slice(), &expected.finalize()[..]);
            } else {
                assert!(bytes.is_empty(), "{mode}");
            }
        }
    }
}
