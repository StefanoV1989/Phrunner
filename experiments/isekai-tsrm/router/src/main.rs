//! Opt-in standalone Axum router gate, patterned after production Job/admission.
//! This binary is only built against the patched disposable SDK. The PHP owner
//! thread owns all C state; network tasks send owned requests and receive bytes.
use axum::{body::{Body,to_bytes},extract::{Request,State},http::{HeaderMap,HeaderName,HeaderValue,StatusCode},response::Response,routing::{get,post},Router};
use std::{ffi::CString,sync::{Arc,mpsc,atomic::{AtomicUsize,Ordering}},time::Duration};
use tokio::sync::{Semaphore,OwnedSemaphorePermit,oneshot};
// Use exactly the Linux process-signal implementation of the main server.
#[path="../../../../src/shutdown.rs"]
mod shutdown;
const CAP:usize=32;
#[repr(C)]
struct NativeResponse { status:i32, headers_len:usize, body_len:usize, headers:[u8;4096],body:[u8;2048] }
impl Default for NativeResponse {fn default()->Self{Self{status:0,headers_len:0,body_len:0,headers:[0;4096],body:[0;2048]}}}
extern "C" {
    fn isekai_router_init()->i32;
    fn isekai_router_admit(slot:u32,generation:u64,token:i32,cancel:i32,uri:*const std::ffi::c_char,auth:*const std::ffi::c_char,cookie:*const std::ffi::c_char,body:*const u8,len:usize,delay_ms:u64)->i32;
    fn isekai_router_next(wait_ms:u64,id:*mut u32,generation:*mut u64,out:*mut NativeResponse)->i32;
    fn isekai_router_abandon(id:u32,generation:u64)->i32;
    fn isekai_router_shutdown()->i32;
}
#[derive(Default)]
struct Stats {active:AtomicUsize,peak:AtomicUsize,admitted:AtomicUsize,completed:AtomicUsize,abandoned:AtomicUsize,rejected:AtomicUsize}
struct Job {
    token:i32,cancel:i32,uri:CString,auth:CString,cookie:CString,body:Vec<u8>,delay:u64,
    reply:oneshot::Sender<Response>,_permit:OwnedSemaphorePermit,
}
#[derive(Clone)]
struct App {tx:mpsc::SyncSender<Job>,admission:Arc<Semaphore>,stats:Arc<Stats>}
fn plain(status:StatusCode,text:&'static str)->Response {Response::builder().status(status).body(Body::from(text)).unwrap()}
fn single<'a>(headers:&'a HeaderMap,name:&str)->Option<&'a str>{
    let mut values=headers.get_all(name).iter();
    let value=values.next()?.to_str().ok()?;
    if values.next().is_some(){return None} Some(value)
}
async fn route(State(app):State<App>,req:Request)->Response {
    let permit=match app.admission.clone().try_acquire_owned(){
        Ok(p)=>p,Err(_)=>{app.stats.rejected.fetch_add(1,Ordering::Relaxed);return plain(StatusCode::SERVICE_UNAVAILABLE,"admission full")}
    };
    let (parts,body)=req.into_parts();
    let Some(query)=parts.uri.query() else{return plain(StatusCode::BAD_REQUEST,"query")};
    let Some((token,cancel))=query.strip_prefix("token=").and_then(|s|s.split_once("&cancel="))
        .and_then(|(t,c)|Some((t.parse::<i32>().ok()?,c.parse::<i32>().ok()?))) else{return plain(StatusCode::BAD_REQUEST,"query")};
    if token<=0||!(0..=1).contains(&cancel)||query!=format!("token={token}&cancel={cancel}") {return plain(StatusCode::BAD_REQUEST,"query")}
    let headers=&parts.headers;
    let Some(auth)=single(headers,"x-probe") else{return plain(StatusCode::BAD_REQUEST,"header")};
    let Some(cookie)=single(headers,"cookie") else{return plain(StatusCode::BAD_REQUEST,"cookie")};
    if auth!=format!("h{token}")||cookie!=format!("probe=c{token}")||single(headers,"content-type")!=Some("application/x-www-form-urlencoded"){return plain(StatusCode::BAD_REQUEST,"metadata")}
    let delay=match headers.get("x-isekai-wait"){None=>10,Some(_)=>match single(headers,"x-isekai-wait").and_then(|s|s.parse::<u64>().ok()){Some(n) if (1..=2000).contains(&n)=>n,_=>return plain(StatusCode::BAD_REQUEST,"wait")}};
    let uri=CString::new(format!("/isekai?{query}")).unwrap();
    let auth=CString::new(auth).unwrap();let cookie=CString::new(cookie).unwrap();
    let body=match tokio::time::timeout(Duration::from_secs(2),to_bytes(body,255)).await{
        Ok(Ok(b))=>b,Ok(Err(_))=>return plain(StatusCode::PAYLOAD_TOO_LARGE,"body"),Err(_)=>return plain(StatusCode::REQUEST_TIMEOUT,"body deadline")
    };
    if body.as_ref()!=format!("value=b{token}").as_bytes(){return plain(StatusCode::BAD_REQUEST,"body mismatch")}
    let (reply,rx)=oneshot::channel();
    let job=Job{token,cancel,uri,auth,cookie,body:body.to_vec(),delay,reply,_permit:permit};
    if app.tx.try_send(job).is_err(){app.stats.rejected.fetch_add(1,Ordering::Relaxed);return plain(StatusCode::SERVICE_UNAVAILABLE,"owner unavailable")}
    match tokio::time::timeout(Duration::from_secs(5),rx).await{
        Ok(Ok(r))=>r,Ok(Err(_))=>plain(StatusCode::SERVICE_UNAVAILABLE,"owner stopped"),
        Err(_)=>plain(StatusCode::GATEWAY_TIMEOUT,"request deadline")
    }
}
async fn stats(State(app):State<App>)->String{
    let s=&app.stats;
    format!("{} {} {} {} {} {}",s.active.load(Ordering::SeqCst),s.peak.load(Ordering::SeqCst),s.admitted.load(Ordering::SeqCst),s.completed.load(Ordering::SeqCst),s.abandoned.load(Ordering::SeqCst),s.rejected.load(Ordering::SeqCst))
}
fn response(out:NativeResponse)->Response{
    assert!(out.headers_len<=out.headers.len()&&out.body_len<=out.body.len());
    let mut r=Response::builder().status(StatusCode::from_u16(out.status.try_into().unwrap()).unwrap())
        .body(Body::from(out.body[..out.body_len].to_vec())).unwrap();
    for line in out.headers[..out.headers_len].split(|&b|b==b'\n'){
        let line=line.strip_suffix(b"\r").unwrap_or(line);if line.is_empty(){continue}
        let colon=line.iter().position(|&b|b==b':').expect("header colon");
        let name=HeaderName::from_bytes(&line[..colon]).expect("header name");
        let value=&line[colon+1..];let value=value.strip_prefix(b" ").unwrap_or(value);
        assert!(!matches!(name.as_str(),"content-length"|"connection"|"transfer-encoding"));
        r.headers_mut().append(name,HeaderValue::from_bytes(value).expect("header value"));
    }
    r
}
fn owner(rx:mpsc::Receiver<Job>,s:Arc<Stats>,started:mpsc::SyncSender<()>) {
    // Explicit Rust references keep the exported readiness functions in the
    // final binary even when native archive is supplied at link-arg time.
    use isekai_fixed32_readiness as broker;
    std::hint::black_box((broker::isekai_ready_init,broker::isekai_ready_submit,broker::isekai_ready_cancel,
        broker::isekai_ready_take,broker::isekai_ready_pending,broker::isekai_ready_shutdown));
    assert_eq!(unsafe{isekai_router_init()},1);
    started.send(()).unwrap();
    let mut slots:[Option<Job>;CAP]=std::array::from_fn(|_|None);
    let mut generations=[0u64;CAP];
    let mut closed=false;
    loop{
        // A dropped response receiver is cancellation, not permission to
        // reuse the slot before joining readiness and completing PHP shutdown.
        for i in 0..CAP{
            if slots[i].as_ref().is_some_and(|j|j.reply.is_closed()){
                assert_eq!(unsafe{isekai_router_abandon(i as u32,generations[i])},1);
                s.abandoned.fetch_add(1,Ordering::SeqCst);s.active.fetch_sub(1,Ordering::SeqCst);
                slots[i].take();
            }
        }
        // Admit continuously; no batch barrier. Admission permit is owned by
        // Job until native cleanup finishes or a queued request is discarded.
        while !closed{
            let Some(i)=slots.iter().position(Option::is_none) else{break};
            let active=slots.iter().any(Option::is_some);
            let item=if active{match rx.try_recv(){Ok(j)=>Some(j),Err(mpsc::TryRecvError::Empty)=>None,Err(mpsc::TryRecvError::Disconnected)=>{closed=true;None}}}
                else{match rx.recv(){Ok(j)=>Some(j),Err(_)=>{closed=true;None}}};
            let Some(j)=item else{break};
            if j.reply.is_closed(){continue}
            generations[i]=generations[i].checked_add(1).expect("generation exhausted");
            assert_eq!(unsafe{isekai_router_admit(i as u32,generations[i],j.token,j.cancel,j.uri.as_ptr(),j.auth.as_ptr(),j.cookie.as_ptr(),j.body.as_ptr(),j.body.len(),j.delay)},1);
            slots[i]=Some(j);
            let n=s.active.fetch_add(1,Ordering::SeqCst)+1;
            s.peak.fetch_max(n,Ordering::SeqCst);s.admitted.fetch_add(1,Ordering::SeqCst);
        }
        if slots.iter().all(Option::is_none){if closed{break}continue}
        let (mut id,mut generation)=(0,0);
        let mut out=NativeResponse::default();
        match unsafe{isekai_router_next(2,&mut id,&mut generation,&mut out)}{
            0=>{},1=>{
                let i=id as usize;assert!(i<CAP&&generations[i]==generation);
                let j=slots[i].take().expect("live slot");
                s.completed.fetch_add(1,Ordering::SeqCst);s.active.fetch_sub(1,Ordering::SeqCst);
                let _=j.reply.send(response(out));
            },_=>panic!("readiness broker failure")
        }
    }
    assert_eq!(unsafe{isekai_router_shutdown()},1);
    assert_eq!(s.active.load(Ordering::SeqCst),0);
    let admitted=s.admitted.load(Ordering::SeqCst);
    let completed=s.completed.load(Ordering::SeqCst);
    let abandoned=s.abandoned.load(Ordering::SeqCst);
    assert_eq!(admitted,completed+abandoned);
    println!("ISEKAI_ROUTER_OWNER_DRAINED admitted={admitted} completed={completed} abandoned={abandoned}");
}
fn main(){
    // Reserve SIGINT/SIGTERM before spawning PHP or any Tokio worker.
    // Zend may install signal handlers; blocked control signals are consumed
    // through signalfd instead of competing process-wide async handlers.
    let shutdown_fd=shutdown::reserve().expect("reserve process shutdown signals");
    let (tx,rx)=mpsc::sync_channel(CAP);let (started,ready)=mpsc::sync_channel(1);
    let stats=Arc::new(Stats::default());let worker_stats=stats.clone();
    let worker=std::thread::Builder::new().name("isekai-owner".into()).spawn(move||owner(rx,worker_stats,started)).unwrap();
    ready.recv().unwrap();
    let app=App{tx,admission:Arc::new(Semaphore::new(CAP)),stats};
    let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
    rt.block_on(async move{
        let signal_fd=tokio::io::unix::AsyncFd::new(shutdown_fd).expect("register shutdown fd");
        let listener=tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let admission=app.admission.clone();
        let router=Router::new().route("/isekai",post(route)).route("/stats",get(stats_handler)).with_state(app);
        println!("ISEKAI_ROUTER_READY {}",listener.local_addr().unwrap().port());
        axum::serve(listener,router).with_graceful_shutdown(async move{
            let signo=shutdown::wait(signal_fd).await.expect("read shutdown signal");
            assert!(signo==libc::SIGINT as u32||signo==libc::SIGTERM as u32);
            admission.close();
            println!("ISEKAI_ROUTER_STOP signal={signo}");
        }).await.unwrap();
    });
    worker.join().unwrap();
}
async fn stats_handler(state:State<App>)->String{stats(state).await}
