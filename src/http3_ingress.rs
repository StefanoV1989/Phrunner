//! Standalone HTTP/3 ingress candidate. Existing HTTP request pipeline is
//! shared, TLS identity comes only from the QUIC handshake.
use crate::{App,Body,Bytes,Reply,MAX_REQUEST,quic_transport::{self,Limits},connection_limit,handle_transport,admitted_body,plain};
use axum::http::{header,Method,StatusCode,Version,Response,HeaderValue};
use axum::{Router,middleware::{self,Next},extract::Request};
use bytes::Buf;
use http_body::Body as HttpBody;
use std::{future::poll_fn,io,net::SocketAddr,pin::Pin,sync::Arc,time::Duration};
use tokio::{sync::Semaphore,task::{JoinHandle,JoinSet},time::timeout};
const HANDSHAKE:Duration=Duration::from_secs(5);
const REQUEST_BODY:Duration=Duration::from_secs(15);
const WRITE:Duration=Duration::from_secs(30);
const BODY_SLOTS:usize=8;
// Test-only diagnostics are deliberately phase labels, never request paths,
// credentials, cookie values, body bytes or raw protocol error strings.
fn phase(enabled:bool,label:&'static str){if enabled{eprintln!("SERVER_HTTP3_PHASE {label}")}}
// Only the enabled TCP router acquires this layer; the ordinary router
// remains unchanged. Short lifetime bounds stale hints on restart.
pub fn tcp_router(router:Router,port:Option<u16>)->Router{
    let Some(port)=port else{return router};
    let value=HeaderValue::from_str(&format!("h3=\":{port}\"; ma=60")).expect("valid Alt-Svc");
    router.layer(middleware::from_fn(move|req:Request,next:Next|{
        let value=value.clone();async move{
            let mut response=next.run(req).await;
            if response.status().is_success(){response.headers_mut().insert(header::ALT_SVC,value);}
            response
        }
    }))
}
pub struct Running{endpoint:quinn::Endpoint,task:JoinHandle<()>}
impl Drop for Running{
    fn drop(&mut self){self.endpoint.close(0u32.into(),b"shutdown");self.task.abort();}
}
pub fn start(app:Arc<App>,local:SocketAddr,tls:&rustls::ServerConfig,limits:Limits,access:Option<Arc<connection_limit::Limit>>)->io::Result<Running>{
    let endpoint=quic_transport::endpoint(quic_transport::bind_loopback(local)?,quic_transport::server_config(tls,&limits)?)?;
    let worker=endpoint.clone();
    let diagnostics=std::env::var_os("SAKER_HTTP3_TEST_TRACE").as_deref()==Some(std::ffi::OsStr::new("1"));
    let task=tokio::spawn(async move{
        let slots=Arc::new(Semaphore::new(limits.max_connections));
        let bodies=Arc::new(Semaphore::new(BODY_SLOTS));
        let mut connections=JoinSet::new();
        loop{
            tokio::select!{
                _=connections.join_next(),if !connections.is_empty()=>{},
                incoming=worker.accept()=>{
                    let Some(incoming)=incoming else{break};
                    phase(diagnostics,"incoming");
                    let Some(incoming)=quic_transport::validate_peer(incoming)else{phase(diagnostics,"address_retry");continue};
                    let Ok(permit)=slots.clone().try_acquire_owned()else{incoming.refuse();continue};
                    let peer=incoming.remote_address();
                    let ip_lease=match &access{Some(l)=>match l.acquire(peer){Some(p)=>Some(p),None=>{incoming.refuse();continue}},None=>None};
                    let (app,limits,bodies)=(app.clone(),limits.clone(),bodies.clone());
                    connections.spawn(async move{
                        let (_permit,_ip_lease)=(permit,ip_lease);
                        let Ok(Ok(conn))=timeout(HANDSHAKE,async move{incoming.await}).await else{phase(diagnostics,"handshake_failed");return};
                        phase(diagnostics,"handshake_ok");
                        let guard=ConnectionGuard(conn.clone());
                        let Some(data)=conn.handshake_data().and_then(|v|v.downcast::<quinn::crypto::rustls::HandshakeData>().ok())else{return};
                        let Some(sni)=data.server_name else{return};
                        if data.protocol.as_deref()!=Some(b"h3")||!app.hosts.iter().any(|h|h.eq_ignore_ascii_case(&sni)){phase(diagnostics,"identity_rejected");return}
                        let Ok(Ok(mut h3))=timeout(HANDSHAKE,limits.h3().build::<_,Bytes>(h3_quinn::Connection::new(conn))).await else{phase(diagnostics,"h3_setup_failed");return};
                        phase(diagnostics,"h3_setup_ok");
                        let mut requests=JoinSet::new();
                        let request_slots=Arc::new(Semaphore::new(limits.max_streams as usize));
                        loop{
                            tokio::select!{
                                _=requests.join_next(),if !requests.is_empty()=>{},
                                resolved=h3.accept()=>{
                                    let Ok(Some(resolver))=resolved else{phase(diagnostics,"accept_closed");break};
                                    phase(diagnostics,"request_accepted");
                                    let Ok(slot)=request_slots.clone().try_acquire_owned()else{drop(resolver);continue};
                                    let (app,bodies,sni)=(app.clone(),bodies.clone(),sni.clone());
                                    requests.spawn(async move{
                                        let _slot=slot;
                                        let Ok(Ok((mut req,mut stream)))=timeout(HANDSHAKE,resolver.resolve_request()).await else{phase(diagnostics,"headers_failed");return};
                                        phase(diagnostics,"headers_ok");
                                        *req.version_mut()=Version::HTTP_3;
                                        let head=req.method()==Method::HEAD;
                                        let invalid=req.uri().scheme_str()!=Some("https")||
                                            req.uri().authority().is_none_or(|a|a.as_str().contains('@')||!a.host().eq_ignore_ascii_case(&sni))||
                                            req.headers().keys().any(|n|forbidden(n.as_str()))||
                                            req.headers().get_all(header::TE).iter().any(|v|!v.as_bytes().eq_ignore_ascii_case(b"trailers"))||
                                            req.headers().get_all(header::CONTENT_LENGTH).iter().count()>1;
                                        let declared=req.headers().get(header::CONTENT_LENGTH).map(|v|v.to_str().ok().and_then(|s|s.parse::<usize>().ok()));
                                        let response:Reply=if invalid||declared==Some(None){
                                            plain(StatusCode::BAD_REQUEST,"Invalid HTTP/3 request")
                                        }else if req.method()==Method::CONNECT{
                                            plain(StatusCode::METHOD_NOT_ALLOWED,"HTTP/3 CONNECT unsupported")
                                        }else if declared.flatten().is_some_and(|n|n>MAX_REQUEST){
                                            plain(StatusCode::PAYLOAD_TOO_LARGE,"Request too large")
                                        }else{
                                            let result=timeout(REQUEST_BODY,async{
                                                let mut data=Vec::new();
                                                let mut permit=None;
                                                while let Some(mut chunk)=stream.recv_data().await.map_err(|_|StatusCode::BAD_REQUEST)?{
                                                    let len=chunk.remaining();
                                                    if len>MAX_REQUEST-data.len(){return Err(StatusCode::PAYLOAD_TOO_LARGE)}
                                                    if len!=0&&permit.is_none(){
                                                        permit=Some(Arc::new(bodies.clone().try_acquire_owned().map_err(|_|StatusCode::SERVICE_UNAVAILABLE)?));
                                                    }
                                                    if len!=0{data.extend_from_slice(&chunk.copy_to_bytes(len));}
                                                }
                                                phase(diagnostics,"data_eof");
                                                if declared.flatten().is_some_and(|n|n!=data.len()){return Err(StatusCode::BAD_REQUEST)}
                                                // Trailers are not part of the current ingress contract.
                                                if stream.recv_trailers().await.map_err(|_|StatusCode::BAD_REQUEST)?.is_some(){return Err(StatusCode::BAD_REQUEST)}
                                                phase(diagnostics,"trailers_ok");
                                                Ok(match permit{Some(p)=>admitted_body(data,p),None=>Body::empty()})
                                            }).await;
                                            match result{
                                                Ok(Ok(body))=>handle_transport(app,peer,local,true,req.map(|_|body)).await,
                                                Ok(Err(status))=>plain(status,"HTTP/3 request rejected"),
                                                Err(_)=>plain(StatusCode::REQUEST_TIMEOUT,"Request body timeout"),
                                            }
                                        };
                                        phase(diagnostics,"response_ready");
                                        let (mut parts,mut body)=response.into_parts();
                                        for name in ["connection","transfer-encoding","keep-alive","upgrade","proxy-connection","trailer","te","proxy-authenticate","proxy-authorization"]{parts.headers.remove(name);}
                                        let no_body=head||parts.status.is_informational()||matches!(parts.status,StatusCode::NO_CONTENT|StatusCode::NOT_MODIFIED);
                                        if !matches!(timeout(WRITE,stream.send_response(Response::from_parts(parts,()))).await,Ok(Ok(()))){phase(diagnostics,"response_headers_failed");stream.stop_stream(h3::error::Code::H3_INTERNAL_ERROR);return}
                                        phase(diagnostics,"response_headers_sent");
                                        if !no_body{
                                            loop{
                                                let frame=poll_fn(|cx|Pin::new(&mut body).poll_frame(cx)).await;
                                                match frame{
                                                    Some(Ok(frame))=>match frame.into_data(){
                                                        Ok(data)=>{if !matches!(timeout(WRITE,stream.send_data(data)).await,Ok(Ok(()))){return}},
                                                        Err(_)=>return,
                                                    },
                                                    Some(Err(_))=>return,
                                                    None=>break,
                                                }
                                            }
                                        }
                                        if matches!(timeout(WRITE,stream.finish()).await,Ok(Ok(()))){phase(diagnostics,"response_finished");}
                                        else{phase(diagnostics,"finish_failed");stream.stop_stream(h3::error::Code::H3_INTERNAL_ERROR);}
                                    });
                                }
                            }
                        }
                        drop(guard);
                    });
                }
            }
        }
    });
    println!("SERVER_HTTP3_STANDALONE_READY {local}");
    Ok(Running{endpoint,task})
}
struct ConnectionGuard(quinn::Connection);
impl Drop for ConnectionGuard{fn drop(&mut self){self.0.close(0u32.into(),b"connection closed");}}
fn forbidden(name:&str)->bool{matches!(name,"connection"|"transfer-encoding"|"keep-alive"|"upgrade"|"proxy-connection"|"trailer"|"proxy-authenticate"|"proxy-authorization")}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn reject_connection_specific_fields(){
        for h in ["connection","upgrade","transfer-encoding","proxy-connection"]{assert!(forbidden(h))}
        for h in ["content-length","authorization","cookie","range"]{assert!(!forbidden(h))}
    }
}
