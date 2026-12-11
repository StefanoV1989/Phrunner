//! Explicit administrator-pinned HTTP(S) upstreams. No client-selected destination.
use axum::{body::{Body,Bytes},extract::Request,http::{header,HeaderMap,HeaderName,HeaderValue,Method,Response,StatusCode,Uri,Version}};
use http_body::{Body as HttpBody,Frame,SizeHint};
use hyper_util::rt::TokioIo;
use serde::Deserialize;
use std::{collections::HashSet,future::Future,io::{self,Read},net::{IpAddr,SocketAddr},path::{Path,PathBuf},pin::Pin,sync::Arc,task::{Context,Poll},time::Duration};
use tokio::{io::{AsyncRead,AsyncWrite},net::TcpStream,sync::{Semaphore,OwnedSemaphorePermit},task::JoinHandle,time::{Instant,Sleep,timeout,timeout_at}};
fn default_slots()->usize{32}
fn default_connect()->u64{3000}
fn default_timeout()->u64{30000}
fn default_upload()->usize{8}
fn default_download()->u64{256}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config{
    routes:Vec<RouteConfig>,
    #[serde(default="default_slots")] max_inflight:usize,
    #[serde(default="default_connect")] connect_timeout_ms:u64,
    #[serde(default="default_timeout")] timeout_ms:u64,
    #[serde(default="default_upload")] max_request_mib:usize,
    #[serde(default="default_download")] max_response_mib:u64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RouteConfig{
    prefix:String,address:SocketAddr,host:String,
    #[serde(default)] tls:bool,
    ca_file:Option<PathBuf>,
    #[serde(default)] forward_authorization:bool,
}
struct Route{
    prefix:String,address:SocketAddr,host:HeaderValue,
    tls:Option<(Arc<rustls::ClientConfig>,rustls::pki_types::ServerName<'static>)>,
    forward_authorization:bool,
}
pub struct Policy{routes:Vec<Route>,slots:Arc<Semaphore>,connect:Duration,total:Duration,upload:usize,download:u64}
fn valid_prefix(p:&str)->bool{
    p.len()<=512&&p.ends_with('/')&&p.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'/'|b'_'|b'-'))&&crate::routing::normalize(p).as_deref()==Some(p)
}
fn valid_host(s:&str)->bool{
    !s.is_empty()&&s.len()<=253&&s.split('.').all(|p|!p.is_empty()&&p.len()<=63&&!p.starts_with('-')&&!p.ends_with('-')&&p.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'-'))
}
impl Config{
    pub fn compile(self,base:&Path,app:&Path,listen:SocketAddr)->Result<Policy,Box<dyn std::error::Error>>{
        if self.routes.is_empty()||self.routes.len()>32||!(1..=128).contains(&self.max_inflight)||
            !(100..=10000).contains(&self.connect_timeout_ms)||!(1000..=300000).contains(&self.timeout_ms)||
            self.connect_timeout_ms>self.timeout_ms||!(1..=16).contains(&self.max_request_mib)||
            !(1..=1024).contains(&self.max_response_mib){return Err("invalid proxy limits".into())}
        let mut seen=HashSet::new();let mut routes=Vec::new();
        for r in self.routes{
            // The initial upstream boundary deliberately allows only a pinned
            // local address. No DNS lookup, redirects or arbitrary remote ports.
            if !valid_prefix(&r.prefix)||!seen.insert(r.prefix.clone())||!r.address.ip().is_loopback()||
                r.address.port()<1024||r.address.port()==listen.port()||!valid_host(&r.host){return Err("invalid proxy prefix, loopback upstream or host".into())}
            let tls=if r.tls{
                use rustls::pki_types::{CertificateDer,pem::PemObject,ServerName};
                use std::os::unix::fs::{OpenOptionsExt,MetadataExt};
                let path=std::fs::canonicalize(base.join(r.ca_file.ok_or("TLS upstream requires explicit CA file")?))?;
                if path.starts_with(app){return Err("upstream CA must be outside application root".into())}
                let file=std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path)?;
                let m=file.metadata()?;
                if !m.is_file()||m.len()>262144||m.mode()&0o022!=0||(m.uid()!=0&&m.uid()!=unsafe{libc::geteuid()}){return Err("invalid upstream CA file".into())}
                let mut bytes=Vec::new();file.take(262145).read_to_end(&mut bytes)?;
                if bytes.len()>262144{return Err("upstream CA too large".into())}
                let mut roots=rustls::RootCertStore::empty();let mut count=0;
                for cert in CertificateDer::pem_slice_iter(&bytes){roots.add(cert?)?;count+=1;if count>64{return Err("too many upstream CA certificates".into())}}
                if count==0{return Err("empty upstream CA store".into())}
                let name=ServerName::try_from(r.host.clone())?;
                let mut config=rustls::ClientConfig::builder_with_provider(Arc::new(rustls::crypto::ring::default_provider())).with_safe_default_protocol_versions()?.with_root_certificates(roots).with_no_client_auth();
                config.alpn_protocols=vec![b"http/1.1".to_vec()];
                Some((Arc::new(config),name))
            }else{
                if r.ca_file.is_some(){return Err("CA file requires upstream TLS".into())}None
            };
            let default_port=if r.tls{443}else{80};
            let host=if r.address.port()==default_port{r.host.clone()}else{format!("{}:{}",r.host,r.address.port())};
            routes.push(Route{prefix:r.prefix,address:r.address,host:HeaderValue::from_str(&host)?,tls,forward_authorization:r.forward_authorization});
        }
        routes.sort_by_key(|r|std::cmp::Reverse(r.prefix.len()));
        Ok(Policy{routes,slots:Arc::new(Semaphore::new(self.max_inflight)),connect:Duration::from_millis(self.connect_timeout_ms),total:Duration::from_millis(self.timeout_ms),upload:self.max_request_mib*1024*1024,download:self.max_response_mib*1024*1024})
    }
}
fn forbidden(name:&str)->bool{
    matches!(name,"connection"|"keep-alive"|"transfer-encoding"|"upgrade"|"trailer"|"te"|"proxy-connection"|"proxy-authenticate"|"proxy-authorization")
}
fn nominated(headers:&HeaderMap)->Result<HashSet<HeaderName>,()>{
    let mut result=HashSet::new();
    for v in headers.get_all(header::CONNECTION){
        for item in v.to_str().map_err(|_|())?.split(','){
            if result.len()>=64{return Err(())}
            let name=HeaderName::from_bytes(item.trim().as_bytes()).map_err(|_|())?;
            if matches!(name.as_str(),"host"|"content-length"|"transfer-encoding"|"authorization"|"cookie"){return Err(())}
            result.insert(name);
        }
    }
    Ok(result)
}
fn request_headers(headers:&HeaderMap,route:&Route,ip:IpAddr,https:bool,id:Option<&str>)->Result<HeaderMap,()>{
    let nominated=nominated(headers)?;
    if headers.get_all(header::AUTHORIZATION).iter().count()>1{return Err(())}
    let mut result=HeaderMap::new();
    for (name,value) in headers{
        let n=name.as_str();
        if forbidden(n)||nominated.contains(name)||n=="host"||n=="content-length"||n=="expect"||
            n=="forwarded"||n.starts_with("x-forwarded-")||n.starts_with("cf-")||
            matches!(n,"x-real-ip"|"true-client-ip"|"x-request-id"|"x-accel-redirect"|"x-saker-internal")||
            (n=="authorization"&&!route.forward_authorization){continue}
        result.append(name.clone(),value.clone());
    }
    result.insert(header::HOST,route.host.clone());
    result.insert("x-forwarded-for",HeaderValue::from_str(&ip.to_string()).map_err(|_|())?);
    result.insert("x-forwarded-proto",HeaderValue::from_static(if https{"https"}else{"http"}));
    if let Some(id)=id{result.insert("x-request-id",HeaderValue::from_str(id).map_err(|_|())?);}
    // One request per connection initially; no ambiguous reuse or retry.
    result.insert(header::CONNECTION,HeaderValue::from_static("close"));
    Ok(result)
}
fn response_headers(headers:&mut HeaderMap)->Result<(),()>{
    let names=nominated(headers)?;
    for name in names{headers.remove(name);}
    let remove:Vec<_>=headers.keys().filter(|name|forbidden(name.as_str())||matches!(name.as_str(),"x-accel-redirect"|"x-saker-internal")).cloned().collect();
    for name in remove{headers.remove(name);}
    Ok(())
}
fn failure(status:StatusCode,message:&'static str)->Response<Body>{
    Response::builder().status(status).header(header::CACHE_CONTROL,"no-store").body(Body::from(message)).unwrap()
}
trait Io:AsyncRead+AsyncWrite+Unpin+Send{}
impl<T:AsyncRead+AsyncWrite+Unpin+Send> Io for T{}
struct ConnectionGuard(JoinHandle<()>);
impl Drop for ConnectionGuard{fn drop(&mut self){self.0.abort();}}
struct Download{inner:hyper::body::Incoming,_connection:ConnectionGuard,_permit:OwnedSemaphorePermit,deadline:Pin<Box<Sleep>>,left:u64,ended:bool}
impl HttpBody for Download{
    type Data=Bytes;type Error=io::Error;
    fn poll_frame(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<Option<Result<Frame<Bytes>,Self::Error>>>{
        let this=self.get_mut();
        if this.ended{return Poll::Ready(None)}
        if this.deadline.as_mut().poll(cx).is_ready(){
            this.ended=true;return Poll::Ready(Some(Err(io::Error::new(io::ErrorKind::TimedOut,"upstream deadline"))))
        }
        loop{match Pin::new(&mut this.inner).poll_frame(cx){
            Poll::Ready(Some(Ok(frame)))=>match frame.into_data(){
                Ok(bytes)=>{
                    if bytes.len() as u64>this.left{this.ended=true;return Poll::Ready(Some(Err(io::Error::other("upstream body limit"))))}
                    this.left-=bytes.len() as u64;return Poll::Ready(Some(Ok(Frame::data(bytes))))
                },Err(_)=>continue // trailers are deliberately not forwarded
            },
            Poll::Ready(Some(Err(_)))=>{this.ended=true;return Poll::Ready(Some(Err(io::Error::other("upstream body failed"))))},
            Poll::Ready(None)=>{this.ended=true;return Poll::Ready(None)},
            Poll::Pending=>return Poll::Pending,
        }}
    }
    fn is_end_stream(&self)->bool{self.ended||self.inner.is_end_stream()}
    fn size_hint(&self)->SizeHint{self.inner.size_hint()}
}
impl Policy{
    pub fn matches(&self,path:&str)->bool{self.routes.iter().any(|r|path.starts_with(&r.prefix))}
    pub async fn forward(&self,path:&str,target:&str,req:Request,ip:IpAddr,https:bool,id:Option<&str>,allow_auth:bool)->Response<Body>{
        let Some(route)=self.routes.iter().find(|r|path.starts_with(&r.prefix))else{return failure(StatusCode::NOT_FOUND,"Proxy route not found")};
        if matches!(*req.method(),Method::CONNECT|Method::TRACE)||req.headers().contains_key(header::UPGRADE)||req.headers().contains_key(header::EXPECT){
            return failure(StatusCode::BAD_REQUEST,"Unsupported proxy request")
        }
        let Ok(uri)=target.parse::<Uri>()else{return failure(StatusCode::BAD_REQUEST,"Invalid proxy target")};
        if uri.scheme().is_some()||uri.authority().is_some()||!uri.path().starts_with('/')||target.len()>16384{return failure(StatusCode::BAD_REQUEST,"Invalid proxy target")}
        let Ok(mut headers)=request_headers(req.headers(),route,ip,https,id)else{return failure(StatusCode::BAD_REQUEST,"Invalid proxy headers")};
        if !allow_auth{headers.remove(header::AUTHORIZATION);}
        let Ok(permit)=self.slots.clone().try_acquire_owned()else{return failure(StatusCode::SERVICE_UNAVAILABLE,"Proxy admission limit")};
        let deadline=Instant::now()+self.total;
        let method=req.method().clone();
        // Bounded initial upload mode. Chunked uploads are decoded by Hyper;
        // all body data is checked before contacting upstream.
        let body=match timeout_at(deadline,axum::body::to_bytes(req.into_body(),self.upload)).await{
            Ok(Ok(body))=>body,Ok(Err(_))=>return failure(StatusCode::PAYLOAD_TOO_LARGE,"Proxy request body limit"),
            Err(_)=>return failure(StatusCode::REQUEST_TIMEOUT,"Proxy upload timeout")
        };
        let socket=match timeout_at(deadline,timeout(self.connect,async{
            let stream=TcpStream::connect(route.address).await?;
            stream.set_nodelay(true)?;
            let io:Box<dyn Io>=if let Some((config,name))=&route.tls{
                Box::new(tokio_rustls::TlsConnector::from(config.clone()).connect(name.clone(),stream).await?)
            }else{Box::new(stream)};
            Ok::<_,io::Error>(io)
        })).await{
            Ok(Ok(Ok(io)))=>io,Ok(Ok(Err(_)))=>return failure(StatusCode::BAD_GATEWAY,"Upstream unavailable"),
            _=>return failure(StatusCode::GATEWAY_TIMEOUT,"Upstream connect timeout")
        };
        let mut builder=hyper::client::conn::http1::Builder::new();
        builder.max_headers(100).max_buf_size(65536);
        let (mut sender,connection)=match timeout_at(deadline,builder.handshake(TokioIo::new(socket))).await{
            Ok(Ok(pair))=>pair,Ok(Err(_))=>return failure(StatusCode::BAD_GATEWAY,"Upstream handshake failed"),
            Err(_)=>return failure(StatusCode::GATEWAY_TIMEOUT,"Upstream handshake timeout")
        };
        let connection=ConnectionGuard(tokio::spawn(async move{let _=connection.await;}));
        let mut outgoing=Request::new(Body::from(body));
        *outgoing.method_mut()=method.clone();*outgoing.uri_mut()=uri;*outgoing.version_mut()=Version::HTTP_11;*outgoing.headers_mut()=headers;
        let response=match timeout_at(deadline,sender.send_request(outgoing)).await{
            Ok(Ok(response))=>response,Ok(Err(_))=>return failure(StatusCode::BAD_GATEWAY,"Upstream response failed"),
            Err(_)=>return failure(StatusCode::GATEWAY_TIMEOUT,"Upstream response timeout")
        };
        let (mut parts,inner)=response.into_parts();
        if parts.status.is_informational()||response_headers(&mut parts.headers).is_err(){return failure(StatusCode::BAD_GATEWAY,"Invalid upstream response")}
        let bodyless=method==Method::HEAD||matches!(parts.status.as_u16(),204|304);
        if !bodyless&&inner.size_hint().upper().is_some_and(|n|n>self.download){return failure(StatusCode::BAD_GATEWAY,"Upstream body limit")}
        let body=if bodyless||inner.is_end_stream(){Body::empty()}else{
            Body::new(Download{inner,_connection:connection,_permit:permit,deadline:Box::pin(tokio::time::sleep_until(deadline)),left:self.download,ended:false})
        };
        parts.version=Version::HTTP_11;
        let mut response=Response::from_parts(parts,body);
        response.extensions_mut().insert(crate::response_policy::ApplicationResponse);
        response
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn header_boundary(){
        let route=Route{prefix:"/".into(),address:"127.0.0.1:9000".parse().unwrap(),host:"backend.test:9000".parse().unwrap(),tls:None,forward_authorization:false};
        let mut h=HeaderMap::new();h.insert("connection","x-private".parse().unwrap());h.insert("x-private","secret".parse().unwrap());h.insert("x-forwarded-for","fake".parse().unwrap());h.insert("authorization","Bearer secret".parse().unwrap());
        let out=request_headers(&h,&route,"192.0.2.4".parse().unwrap(),true,None).unwrap();
        assert_eq!(out["x-forwarded-for"],"192.0.2.4");assert_eq!(out["x-forwarded-proto"],"https");assert_eq!(out["host"],"backend.test:9000");
        assert!(!out.contains_key("x-private")&&!out.contains_key("authorization"));
        h.insert("connection","host".parse().unwrap());assert!(request_headers(&h,&route,"192.0.2.4".parse().unwrap(),true,None).is_err());
    }
}
