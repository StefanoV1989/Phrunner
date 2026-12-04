//! Linux process supervisor signals. No asynchronous Rust or Zend handler
//! is needed for SIGINT/SIGTERM; all runtime threads inherit the mask.
//! Trusted single-app experimental runtime. Application code/extensions
//! must not change the process control signal mask. Child-process signal
//! inheritance needs explicit management before general CLI supervision.
use std::{io,mem::MaybeUninit,os::fd::{AsRawFd,FromRawFd,OwnedFd}};
use tokio::io::unix::AsyncFd;

pub fn reserve()->io::Result<OwnedFd>{
    // Called once on the main thread before any application/runtime threads.
    unsafe {
        let mut mask=MaybeUninit::<libc::sigset_t>::uninit();
        if libc::sigemptyset(mask.as_mut_ptr())!=0{return Err(io::Error::last_os_error())}
        let mut mask=mask.assume_init();
        if libc::sigaddset(&mut mask,libc::SIGINT)!=0||libc::sigaddset(&mut mask,libc::SIGTERM)!=0{
            return Err(io::Error::last_os_error())
        }
        let err=libc::pthread_sigmask(libc::SIG_BLOCK,&mask,std::ptr::null_mut());
        if err!=0{return Err(io::Error::from_raw_os_error(err))}
        let fd=libc::signalfd(-1,&mask,libc::SFD_CLOEXEC|libc::SFD_NONBLOCK);
        if fd<0{return Err(io::Error::last_os_error())}
        Ok(OwnedFd::from_raw_fd(fd))
    }
}
pub async fn wait(fd:AsyncFd<OwnedFd>)->io::Result<u32>{
    loop{
        let mut ready=fd.readable().await?;
        match ready.try_io(|inner|{
            let mut info=MaybeUninit::<libc::signalfd_siginfo>::uninit();
            let size=std::mem::size_of::<libc::signalfd_siginfo>();
            let n=unsafe{libc::read(inner.get_ref().as_raw_fd(),info.as_mut_ptr().cast(),size)};
            if n<0{return Err(io::Error::last_os_error())}
            if n as usize!=size{return Err(io::Error::new(io::ErrorKind::UnexpectedEof,"short signalfd record"))}
            Ok(unsafe{info.assume_init()}.ssi_signo)
        }){
            Ok(Ok(signal))=>return Ok(signal),
            Ok(Err(e)) if e.kind()==io::ErrorKind::Interrupted=>continue,
            Ok(Err(e))=>return Err(e),
            Err(_)=>continue,
        }
    }
}
