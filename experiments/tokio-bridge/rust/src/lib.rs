// Trusted CLI experiment only: opaque handle, bounded outstanding operations,
// no Zend callbacks on the Rust thread, no shared PHP memory or production hooks.
use std::{
    io::Write,
    net::Ipv4Addr,
    os::unix::{io::AsRawFd, net::UnixStream},
    panic::{catch_unwind, AssertUnwindSafe},
    sync::{mpsc, Arc},
    thread,
    time::Duration,
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpStream,
    sync::mpsc as async_mpsc,
    time::timeout,
};
struct Job { id: u64, payload: Vec<u8> }
struct Done { id: u64, reply: Option<Vec<u8>> }
pub struct Broker {
    tx: Option<async_mpsc::Sender<Job>>,
    rx: mpsc::Receiver<Done>,
    notify: UnixStream,
    thread: Option<thread::JoinHandle<()>>,
    cap: usize,
    pending: usize,
}
impl Drop for Broker {
    fn drop(&mut self) {
        self.tx.take();
        if let Some(t) = self.thread.take() { let _ = t.join(); }
    }
}
async fn exchange(port: u16, payload: Vec<u8>) -> Option<Vec<u8>> {
    timeout(Duration::from_secs(2), async move {
        let mut socket = TcpStream::connect((Ipv4Addr::LOCALHOST, port)).await.ok()?;
        socket.write_all(&payload).await.ok()?;
        let mut reply = Vec::with_capacity(payload.len());
        let mut buf = [0_u8; 1024];
        loop {
            let n = socket.read(&mut buf).await.ok()?;
            if n == 0 || reply.len() + n > 1024 { return None; }
            reply.extend_from_slice(&buf[..n]);
            if reply.contains(&b'\n') { return Some(reply); }
        }
    }).await.ok().flatten()
}
fn create(port: u32, cap: u32) -> Option<Broker> {
    if port == 0 || port > 65535 || cap == 0 || cap > 64 { return None; }
    let (notify, write) = UnixStream::pair().ok()?;
    let write = Arc::new(write);
    let (tx, mut jobs) = async_mpsc::channel::<Job>(cap as usize);
    let (done_tx, rx) = mpsc::channel::<Done>();
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().ok()?;
    let t = thread::Builder::new().name("saker-tokio-probe".into()).spawn(move || {
        rt.block_on(async move {
            while let Some(job) = jobs.recv().await {
                let complete = done_tx.clone();
                let signal = write.clone();
                tokio::spawn(async move {
                    let reply = exchange(port as u16, job.payload).await;
                    if complete.send(Done { id: job.id, reply }).is_ok() {
                        // At most 64 outstanding one-byte notifications; no unbounded producer.
                        let mut stream = &*signal;
                        let _ = stream.write_all(&[1]);
                    }
                });
            }
        });
        // Runtime drop cancels any unfinished tasks on failure/early teardown.
    }).ok()?;
    Some(Broker { tx: Some(tx), rx, notify, thread: Some(t), cap: cap as usize, pending: 0 })
}
#[no_mangle]
pub extern "C" fn saker_probe_new(port: u32, cap: u32) -> *mut Broker {
    catch_unwind(|| create(port, cap).map(|b| Box::into_raw(Box::new(b))).unwrap_or(std::ptr::null_mut()))
        .unwrap_or(std::ptr::null_mut())
}
#[no_mangle]
pub unsafe extern "C" fn saker_probe_fd(b: *mut Broker) -> i32 {
    b.as_ref().map(|v| v.notify.as_raw_fd()).unwrap_or(-1)
}
#[no_mangle]
pub unsafe extern "C" fn saker_probe_submit(b: *mut Broker, id: u64, payload: *const u8, len: u32) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        let Some(b) = b.as_mut() else { return -1; };
        if payload.is_null() || len == 0 || len > 1024 || b.pending >= b.cap { return -1; }
        let payload = std::slice::from_raw_parts(payload, len as usize).to_vec();
        let Some(tx) = b.tx.as_ref() else { return -1; };
        if tx.try_send(Job { id, payload }).is_err() { return -1; }
        b.pending += 1;
        1
    })).unwrap_or(-1)
}
#[no_mangle]
pub unsafe extern "C" fn saker_probe_take(b: *mut Broker, id: *mut u64, out: *mut u8, cap: u32, len: *mut u32) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        let Some(b) = b.as_mut() else { return -1; };
        if id.is_null() || out.is_null() || len.is_null() || cap < 1024 { return -1; }
        match b.rx.try_recv() {
            Ok(done) => {
                if b.pending == 0 { return -1; }
                b.pending -= 1;
                *id = done.id;
                *len = 0;
                let Some(reply) = done.reply else { return -2; };
                std::ptr::copy_nonoverlapping(reply.as_ptr(), out, reply.len());
                *len = reply.len() as u32;
                1
            }
            Err(mpsc::TryRecvError::Empty) => 0,
            Err(mpsc::TryRecvError::Disconnected) => -1,
        }
    })).unwrap_or(-1)
}
#[no_mangle]
pub unsafe extern "C" fn saker_probe_pending(b: *mut Broker) -> i32 {
    b.as_ref().map(|v| v.pending as i32).unwrap_or(-1)
}
#[no_mangle]
pub unsafe extern "C" fn saker_probe_free(b: *mut Broker) {
    if !b.is_null() { let _ = catch_unwind(AssertUnwindSafe(|| drop(Box::from_raw(b)))); }
}
