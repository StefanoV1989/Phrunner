//! Same-process trusted Symfony fixture; no Zend pointers cross the queue.
use axum::{body::{Body,to_bytes},extract::{Request,State},http::{HeaderMap,HeaderName,HeaderValue,StatusCode},response::Response,Router};
use std::{ffi::{CString,c_char},sync::{Arc,mpsc},time::Duration};
use tokio::sync::{Semaphore,OwnedSemaphorePermit,oneshot};
#[path="../../../../src/shutdown.rs"]
mod shutdown;
const CAP:usize=128;
#[repr(C)]
#[derive(Clone,Copy)]
struct Span {ptr:*const u8,len:usize}
impl Span {fn of(x:&[u8])->Self{Self{ptr:x.as_ptr(),len:x.len()}}}
#[repr(C)]
struct Header {name:Span,value:Span}
#[repr(C)]
struct Reply {body:*mut u8,headers:*mut u8,body_cap:usize,header_cap:usize,body_len:usize,header_len:usize,status:i32}
extern "C" {
    fn tensei_global_init(ini:*const c_char)->i32;
    fn tensei_global_end();
    fn tensei_owner_init()->i32;
    fn tensei_owner_end();
    fn tensei_http_request(method:Span,uri:Span,body:Span,headers:*const Header,n:usize,out:*mut Reply)->i32;
}
struct Job {method:String,uri:String,headers:HeaderMap,body:Vec<u8>,reply:oneshot::Sender<Response>,_permit:OwnedSemaphorePermit}
#[derive(Clone)]
struct App{tx:crossbeam_channel::Sender<Job>,admission:Arc<Semaphore>}
fn plain(code:StatusCode,s:&'static str)->Response{Response::builder().status(code).body(Body::from(s)).unwrap()}
async fn route(State(app):State<App>,req:Request)->Response{
    let permit=match app.admission.clone().try_acquire_owned(){Ok(p)=>p,Err(_)=>return plain(StatusCode::SERVICE_UNAVAILABLE,"admission")};
    let (parts,body)=req.into_parts();
    let uri=parts.uri.path_and_query().map(|x|x.as_str()).unwrap_or("/").to_owned();
    if !(uri.starts_with("/probe")||uri.starts_with("/__sandbox/")||uri=="/__jit"){return plain(StatusCode::NOT_FOUND,"CI fixture only")}
    let body=match tokio::time::timeout(Duration::from_secs(5),to_bytes(body,65536)).await{
        Ok(Ok(b))=>b.to_vec(),_=>return plain(StatusCode::BAD_REQUEST,"body")};
    let (reply,rx)=oneshot::channel();
    let job=Job{method:parts.method.as_str().to_owned(),uri,headers:parts.headers,body,reply,_permit:permit};
    if app.tx.try_send(job).is_err(){return plain(StatusCode::SERVICE_UNAVAILABLE,"owner unavailable")}
    // Cancellation does not release the admitted world until restore.
    match tokio::time::timeout(Duration::from_secs(15),rx).await{
        Ok(Ok(r))=>r,Ok(Err(_))=>plain(StatusCode::SERVICE_UNAVAILABLE,"owner stopped"),
        Err(_)=>plain(StatusCode::GATEWAY_TIMEOUT,"deadline")}
}
fn owner(rx:crossbeam_channel::Receiver<Job>,ready:mpsc::Sender<()>,id:usize){
    assert_eq!(unsafe{tensei_owner_init()},1);
    let mut body=vec![0u8;65536];let mut headers=vec![0u8;16384];
    let owner_header=HeaderValue::from_str(&id.to_string()).unwrap();
    ready.send(()).unwrap();drop(ready);
    for job in rx.iter(){
        let hs:Vec<_>=job.headers.iter().map(|(k,v)|Header{name:Span::of(k.as_str().as_bytes()),value:Span::of(v.as_bytes())}).collect();
        let mut out=Reply{body:body.as_mut_ptr(),headers:headers.as_mut_ptr(),body_cap:body.len(),header_cap:headers.len(),body_len:0,header_len:0,status:0};
        assert_eq!(unsafe{tensei_http_request(Span::of(job.method.as_bytes()),Span::of(job.uri.as_bytes()),Span::of(&job.body),hs.as_ptr(),hs.len(),&mut out)},1);
        assert!(out.body_len<=body.len()&&out.header_len<=headers.len());
        let mut res=Response::builder().status(StatusCode::from_u16(out.status.try_into().unwrap()).unwrap()).body(Body::from(body[..out.body_len].to_vec())).unwrap();
        let mut pos=0;
        while pos<out.header_len {
            assert!(out.header_len-pos>=4);
            let k=u16::from_be_bytes([headers[pos],headers[pos+1]]) as usize;
            let v=u16::from_be_bytes([headers[pos+2],headers[pos+3]]) as usize;pos+=4;
            assert!(k+v<=out.header_len-pos);
            let name=HeaderName::from_bytes(&headers[pos..pos+k]).unwrap();pos+=k;
            let value=HeaderValue::from_bytes(&headers[pos..pos+v]).unwrap();pos+=v;
            if !matches!(name.as_str(),"connection"|"content-length"|"transfer-encoding"){res.headers_mut().append(name,value);}
        }
        res.headers_mut().insert("x-tensei-owner",owner_header.clone());
        let _=job.reply.send(res);
    }
    unsafe{tensei_owner_end()};
}
fn main(){
    let args:Vec<_>=std::env::args().collect();assert_eq!(args.len(),4);
    let port:u16=args[1].parse().unwrap();let ini=CString::new(args[2].as_str()).unwrap();
    let owners:usize=args[3].parse().unwrap();assert!((1..=4).contains(&owners));
    let signal=shutdown::reserve().expect("shutdown mask");
    assert_eq!(unsafe{tensei_global_init(ini.as_ptr())},1);
    let (tx,rx)=crossbeam_channel::bounded(CAP);let (started,ready)=mpsc::channel();
    let mut workers=Vec::new();
    for id in 0..owners{
        let r=rx.clone();let s=started.clone();
        workers.push(std::thread::Builder::new().name(format!("tensei-{id}")).spawn(move||owner(r,s,id)).unwrap());
        ready.recv_timeout(Duration::from_secs(60)).expect("owner boot");
    }
    drop(started);drop(rx);
    let admission=Arc::new(Semaphore::new(CAP));let app=App{tx,admission:admission.clone()};
    let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
    rt.block_on(async move{
        let fd=tokio::io::unix::AsyncFd::new(signal).unwrap();
        let listener=tokio::net::TcpListener::bind(("127.0.0.1",port)).await.unwrap();
        let router=Router::new().fallback(route).with_state(app);
        println!("TENSEI_HTTP_READY owners={owners}");
        axum::serve(listener,router).with_graceful_shutdown(async move{
            shutdown::wait(fd).await.unwrap();admission.close();
        }).await.unwrap();
    });
    drop(rt);for w in workers{w.join().unwrap()}
    unsafe{tensei_global_end()};println!("TENSEI_HTTP_DRAINED owners={owners}");
}
