//! CI-only loopback gateway for the disposable COW engine. No PHP runtime is
//! loaded in this process. A Unix socket is assigned to exactly one child.
use axum::{body::{to_bytes,Body},extract::{Request,State},http::{HeaderName,HeaderValue,StatusCode},response::Response,Router};
use serde::{Deserialize,Serialize};
use std::{sync::Arc,time::Duration};
use tokio::{io::{AsyncReadExt,AsyncWriteExt},net::UnixStream,sync::Semaphore};
const MAX:usize=1024*1024;
#[derive(Clone)]
struct App{path:Arc<str>,permits:Arc<Semaphore>,dispatch:Arc<Semaphore>}
#[derive(Serialize)]
struct Job{method:String,uri:String,headers:Vec<(String,String)>,body:String}
#[derive(Deserialize)]
struct Reply{status:u16,headers:Vec<(String,String)>,body:String}
fn response(status:StatusCode)->Response{Response::builder().status(status).body(Body::empty()).unwrap()}
async fn invoke(state:App,job:Job)->Result<Response,Box<dyn std::error::Error+Send+Sync>>{
    let payload=serde_json::to_vec(&job)?;
    if payload.len()>MAX{return Err("oversized IPC job".into())}
    // EAGAIN/queue full is not a dispatched request. Retry only connect,
    // never a submitted job, and keep the entire operation under timeout.
    let mut stream=loop{
        match UnixStream::connect(&*state.path).await{
            Ok(stream)=>break stream,
            Err(e) if e.kind()==std::io::ErrorKind::WouldBlock=>{
                tokio::time::sleep(Duration::from_micros(100)).await;
            },
            Err(e)=>return Err(e.into())
        }
    };
    stream.write_u32(payload.len() as u32).await?;
    stream.write_all(&payload).await?;
    let n=stream.read_u32().await? as usize;
    if n==0||n>MAX{return Err("invalid IPC response size".into())}
    let mut bytes=vec![0;n];stream.read_exact(&mut bytes).await?;
    let reply:Reply=serde_json::from_slice(&bytes)?;
    let status=StatusCode::from_u16(reply.status)?;
    if !status.is_success()&&!status.is_redirection(){return Err("unexpected fixture response".into())}
    let mut res=Response::builder().status(status).body(Body::from(reply.body))?;
    for(name,value) in reply.headers{
        let name=HeaderName::from_bytes(name.as_bytes())?;
        if matches!(name.as_str(),"connection"|"transfer-encoding"|"content-length"|"keep-alive"|"upgrade"|"trailer"){continue}
        res.headers_mut().append(name,HeaderValue::from_str(&value)?);
    }
    Ok(res)
}
async fn handle(State(state):State<App>,req:Request)->Response{
    let Ok(permit)=state.permits.clone().try_acquire_owned()else{return response(StatusCode::SERVICE_UNAVAILABLE)};
    let (parts,body)=req.into_parts();
    let Ok(Ok(bytes))=tokio::time::timeout(Duration::from_secs(10),to_bytes(body,MAX/2)).await else{return response(StatusCode::BAD_REQUEST)};
    let Ok(body)=String::from_utf8(bytes.to_vec())else{return response(StatusCode::BAD_REQUEST)};
    let mut headers=Vec::with_capacity(parts.headers.len());
    for(name,value) in &parts.headers{
        let Ok(value)=value.to_str()else{return response(StatusCode::BAD_REQUEST)};
        headers.push((name.as_str().to_owned(),value.to_owned()));
    }
    let job=Job{method:parts.method.as_str().to_owned(),uri:parts.uri.path_and_query().map_or("/",|v|v.as_str()).to_owned(),headers,body};
    // wrk closes keep-alive connections at each measurement boundary.
    // Once a job is admitted, keep its IPC exchange alive even if the HTTP
    // future is cancelled. Otherwise a child sees a truncated frame/EPIPE
    // and one normal client disconnect can kill the entire master.
    let task=tokio::spawn(async move{
        let _permit=permit;
        let Ok(_dispatch)=state.dispatch.clone().acquire_owned().await else{return response(StatusCode::SERVICE_UNAVAILABLE)};
        match tokio::time::timeout(Duration::from_secs(15),invoke(state,job)).await{
            Ok(Ok(res))=>res,
            Ok(Err(e))=>{eprintln!("ISEKAI_SNAPSHOT_IPC_ERROR {e}");response(StatusCode::BAD_GATEWAY)},
            Err(_)=>{eprintln!("ISEKAI_SNAPSHOT_IPC_TIMEOUT");response(StatusCode::GATEWAY_TIMEOUT)}
        }
    });
    match task.await{
        Ok(res)=>res,
        Err(e)=>{eprintln!("ISEKAI_SNAPSHOT_TASK_ERROR {e}");response(StatusCode::BAD_GATEWAY)}
    }
}
fn main(){
    assert_eq!(std::env::var("GITHUB_ACTIONS").as_deref(),Ok("true"));
    let args:Vec<String>=std::env::args().collect();assert_eq!(args.len(),3);
    let port:u16=args[1].parse().unwrap();assert!(port>0);
    let permits=Arc::new(Semaphore::new(128));
    let app=App{path:Arc::from(args[2].as_str()),permits:permits.clone(),dispatch:Arc::new(Semaphore::new(8))};
    tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap().block_on(async move{
        let listener=tokio::net::TcpListener::bind(("127.0.0.1",port)).await.unwrap();
        println!("ISEKAI_SNAPSHOT_GATEWAY_READY {port}");
        let mut term=tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate()).unwrap();
        axum::serve(listener,Router::new().fallback(handle).with_state(app)).with_graceful_shutdown(async move{term.recv().await;}).await.unwrap();
        // The server stopped accepting requests; detached jobs still own
        // admission. Drain them before Tokio or the master is stopped.
        let _drained=tokio::time::timeout(Duration::from_secs(30),permits.acquire_many_owned(128)).await.expect("snapshot gateway drain timeout").expect("snapshot admission closed");
    });
}
