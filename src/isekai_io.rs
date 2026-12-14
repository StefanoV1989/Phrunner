//! Opt-in owner-thread readiness broker. No Zend pointers cross threads.
//! This is not an independent Zend request context or a database driver.
use std::{cell::RefCell, collections::HashMap, io, os::fd::{AsRawFd, FromRawFd, OwnedFd}, sync::{atomic::{AtomicU64,Ordering},mpsc}, time::{Duration,Instant}};
use tokio::{io::{unix::AsyncFd,Interest},runtime::Handle,task::JoinHandle};
const MAX_WATCHES:usize=64;
const MAX_MS:u64=10_000;
static NEXT:AtomicU64=AtomicU64::new(1);
fn ticket()->Option<u64>{NEXT.fetch_update(Ordering::Relaxed,Ordering::Relaxed,|n|if n<i64::MAX as u64{Some(n+1)}else{None}).ok()}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
struct Completion { scope:u64, id:u64, status:i32 }
struct Scope {
    id:u64,
    rt:Handle,
    tx:mpsc::Sender<Completion>,
    rx:mpsc::Receiver<Completion>,
    watches:HashMap<u64,JoinHandle<()>>,
}
thread_local! {static ACTIVE:RefCell<Option<Scope>>=const {RefCell::new(None)};}
pub struct RequestGuard { id:u64, _owner:std::marker::PhantomData<std::rc::Rc<()>> }
impl RequestGuard {
    pub fn begin(rt:Handle)->Option<Self>{
        ACTIVE.with(|s|{
            let mut s=s.borrow_mut();
            if s.is_some(){return None}
            let id=ticket()?;let (tx,rx)=mpsc::channel();
            *s=Some(Scope{id,rt,tx,rx,watches:HashMap::new()});
            Some(Self{id,_owner:std::marker::PhantomData})
        })
    }
}
impl Drop for RequestGuard {
    fn drop(&mut self){
        let mut scope=ACTIVE.with(|s|s.borrow_mut().take()).expect("missing Isekai I/O owner");
        assert_eq!(scope.id,self.id,"Isekai I/O owner mismatch");
        for (_,task) in &scope.watches{task.abort();}
        // Await cancellation, so duplicated descriptors cannot survive into the
        // next request. No Zend memory is involved in this async work.
        scope.rt.block_on(async{for (_,task) in scope.watches.drain(){let _=task.await;}});
    }
}
fn dup_socket(fd:i32)->io::Result<OwnedFd>{
    let flags=unsafe{libc::fcntl(fd,libc::F_GETFL)};
    if flags<0||flags&libc::O_NONBLOCK==0{return Err(io::Error::new(io::ErrorKind::InvalidInput,"nonblocking socket required"))}
    let mut kind:libc::c_int=0;let mut len=std::mem::size_of_val(&kind) as libc::socklen_t;
    if unsafe{libc::getsockopt(fd,libc::SOL_SOCKET,libc::SO_TYPE,(&mut kind as *mut libc::c_int).cast(),&mut len)}!=0||kind!=libc::SOCK_STREAM{return Err(io::Error::new(io::ErrorKind::InvalidInput,"stream socket required"))}
    let dup=unsafe{libc::fcntl(fd,libc::F_DUPFD_CLOEXEC,0)};
    if dup<0{return Err(io::Error::last_os_error())}
    Ok(unsafe{OwnedFd::from_raw_fd(dup)})
}
fn watch(fd:i32,ms:u64)->Option<u64>{
    if ms==0||ms>MAX_MS{return None}
    ACTIVE.with(|cell|{
        let mut cell=cell.borrow_mut();let s=cell.as_mut()?;
        if s.watches.len()>=MAX_WATCHES{return None}
        let fd=dup_socket(fd).ok()?;let id=ticket()?;let scope=s.id;let tx=s.tx.clone();
        let handle=s.rt.spawn(async move{
            let status=match AsyncFd::with_interest(fd,Interest::READABLE){
                Ok(sock)=>match tokio::time::timeout(Duration::from_millis(ms),sock.readable()).await{
                    Ok(Ok(_))=>1,Ok(Err(_))=>-1,Err(_)=>0
                },
                Err(_)=>-1
            };
            let _=tx.send(Completion{scope,id,status});
        });
        s.watches.insert(id,handle);Some(id)
    })
}
fn next(ms:u64)->Option<Completion>{
    if ms==0||ms>MAX_MS{return None}
    ACTIVE.with(|cell|{
        let mut cell=cell.borrow_mut();let s=cell.as_mut()?;
        let deadline=Instant::now()+Duration::from_millis(ms);
        while !s.watches.is_empty(){
            let c=s.rx.recv_timeout(deadline.saturating_duration_since(Instant::now())).ok()?;
            if c.scope!=s.id{continue}
            if let Some(task)=s.watches.remove(&c.id){
                // Completion contains only IDs/status. Join before releasing the slot.
                if s.rt.block_on(task).is_err(){return Some(Completion{status:-1,..c})}
                return Some(c)
            }
        }
        None
    })
}
fn cancel(id:u64)->bool{
    ACTIVE.with(|cell|{
        let mut cell=cell.borrow_mut();let Some(s)=cell.as_mut() else{return false};
        let Some(task)=s.watches.remove(&id) else{return false};
        task.abort();let _=s.rt.block_on(task);true
    })
}
#[no_mangle]
pub extern "C" fn pr_isekai_io_watch(fd:i32,ms:u64)->i64{watch(fd,ms).map_or(-1,|n|n as i64)}
#[no_mangle]
pub extern "C" fn pr_isekai_io_next(ms:u64,status:*mut i32)->i64{
    if status.is_null(){return -1}
    match next(ms){Some(c)=>{unsafe{*status=c.status};c.id as i64},None=>0}
}
#[no_mangle]
pub extern "C" fn pr_isekai_io_cancel(id:u64)->i32{i32::from(cancel(id))}
#[cfg(test)]
mod tests{
    use super::*;
    use std::{io::{Read,Write},os::unix::net::UnixStream};
    #[test]
    fn readiness_owner_cancel_and_next_request(){
        let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
        let (mut a,mut b)=UnixStream::pair().unwrap();a.set_nonblocking(true).unwrap();
        assert!(watch(a.as_raw_fd(),100).is_none());
        let g=RequestGuard::begin(rt.handle().clone()).unwrap();
        assert!(RequestGuard::begin(rt.handle().clone()).is_none());
        let first=watch(a.as_raw_fd(),1000).unwrap();
        b.write_all(b"x").unwrap();
        let c=next(1000).unwrap();assert_eq!((c.id,c.status),(first,1));
        let mut byte=[0];a.read_exact(&mut byte).unwrap();assert_eq!(byte,[b'x']);
        let timeout=watch(a.as_raw_fd(),10).unwrap();let c=next(1000).unwrap();assert_eq!((c.id,c.status),(timeout,0));
        let old=watch(a.as_raw_fd(),1000).unwrap();assert!(cancel(old));assert!(!cancel(old));
        let pending=watch(a.as_raw_fd(),1000).unwrap();drop(g);
        let _g=RequestGuard::begin(rt.handle().clone()).unwrap();assert!(!cancel(pending));
        assert!(next(10).is_none());let new=watch(a.as_raw_fd(),1000).unwrap();assert!(new>pending);
        b.write_all(b"y").unwrap();let c=next(1000).unwrap();assert_eq!((c.id,c.status),(new,1));
        a.read_exact(&mut byte).unwrap();assert_eq!(byte,[b'y']);
    }
    #[test]
    fn bounded_and_thread_affine(){
        let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
        let (a,_b)=UnixStream::pair().unwrap();
        let _g=RequestGuard::begin(rt.handle().clone()).unwrap();
        assert!(watch(a.as_raw_fd(),100).is_none());a.set_nonblocking(true).unwrap();
        let fd=a.as_raw_fd();let ids:Vec<_>=(0..MAX_WATCHES).map(|_|watch(fd,1000).unwrap()).collect();
        assert!(watch(fd,1000).is_none());
        let id=ids[0];std::thread::spawn(move||{assert!(!cancel(id));assert!(watch(fd,100).is_none())}).join().unwrap();
        for id in ids{assert!(cancel(id));}
    }
}
