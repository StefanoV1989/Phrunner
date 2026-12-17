//! Explicit administrator-pinned HTTP(S) upstreams. No client-selected destination.
use axum::{body::{Body,Bytes},extract::Request,http::{header,HeaderMap,HeaderName,HeaderValue,Method,Response,StatusCode,Uri,Version}};
use http_body::{Body as HttpBody,Frame,SizeHint};
use hyper_util::rt::TokioIo;
use serde::Deserialize;
use crate::load_balance::{Group as Balance,Mode,Selection};
use std::{collections::HashSet,future::Future,io::{self,Read},net::{IpAddr,SocketAddr},path::{Path,PathBuf},pin::Pin,sync::{Arc,Mutex,atomic::{AtomicU8,Ordering}},task::{Context,Poll},time::Duration};
use tokio::{io::{AsyncRead,AsyncWrite},net::TcpStream,sync::{Semaphore,OwnedSemaphorePermit},task::JoinHandle,time::{Instant,Sleep,timeout,timeout_at}};
fn default_slots()->usize{32}
fn default_connect()->u64{3000}
fn default_timeout()->u64{30000}
fn default_upload()->usize{8}
fn default_download()->u64{256}
fn default_idle_ms()->u64{15000}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config{
    routes:Vec<RouteConfig>,
    #[serde(default)] allowed_remote:Vec<SocketAddr>,
    #[serde(default="default_slots")] max_inflight:usize,
    #[serde(default="default_connect")] connect_timeout_ms:u64,
    #[serde(default="default_timeout")] timeout_ms:u64,
    #[serde(default="default_upload")] max_request_mib:usize,
    #[serde(default="default_download")] max_response_mib:u64,
    #[serde(default)] pool_idle_per_route:usize,
    #[serde(default="default_idle_ms")] pool_idle_timeout_ms:u64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RouteConfig{
    prefix:String,address:Option<SocketAddr>,host:Option<String>,
    tls:Option<bool>,
    ca_file:Option<PathBuf>,
    #[serde(default)] upstreams:Vec<UpstreamConfig>,
    balance:Option<Mode>,
    max_fails:Option<u32>,
    fail_timeout_ms:Option<u64>,
    #[serde(default)] failure_statuses:Vec<u16>,
    #[serde(default)] forward_authorization:bool,
    #[serde(default)] stream_upload:bool,
    sse_max_duration_ms:Option<u64>,
    sse_idle_timeout_ms:Option<u64>,
    websocket_max_duration_ms:Option<u64>,
    websocket_idle_timeout_ms:Option<u64>,
    #[serde(default)] websocket_origins:Vec<String>,
}
fn default_weight()->u32{1}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct UpstreamConfig{address:SocketAddr,host:String,#[serde(default)] tls:bool,ca_file:Option<PathBuf>,#[serde(default="default_weight")] weight:u32}
struct RouteGroup{prefix:String,members:Vec<Route>,balance:Option<Arc<Balance>>,failure_statuses:Vec<u16>}
struct Route{
    prefix:String,address:SocketAddr,host:HeaderValue,
    tls:Option<(Arc<rustls::ClientConfig>,rustls::pki_types::ServerName<'static>)>,
    forward_authorization:bool,
    stream_upload:bool,pool:Arc<Pool>,sse:Option<(Duration,Duration)>,websocket:Option<WebSocket>,
    #[cfg(feature="experimental-ci-snapshot-bridge")]
    fixture_peer:Option<FixturePeer>,
}
#[cfg(feature="experimental-ci-snapshot-bridge")]
struct FixturePeer{
    path:PathBuf,pid:i32,uid:u32,gid:u32,life:std::os::fd::OwnedFd,
}
#[cfg(feature="experimental-ci-snapshot-bridge")]
impl FixturePeer{
    fn alive(&self)->bool{
        use std::os::fd::AsRawFd;
        let mut p=libc::pollfd{fd:self.life.as_raw_fd(),events:libc::POLLIN,revents:0};
        (unsafe{libc::poll(&mut p,1,0)})==0
    }
    async fn connect(&self)->io::Result<Box<dyn Io>>{
        if !self.alive(){return Err(io::Error::other("snapshot peer retired"))}
        let stream=tokio::net::UnixStream::connect(&self.path).await?;
        let peer=stream.peer_cred()?;
        if peer.pid()!=Some(self.pid)||peer.uid()!=self.uid||peer.gid()!=self.gid||!self.alive(){
            return Err(io::Error::other("snapshot peer identity changed"))
        }
        // No HTTP handshake or body has been handed to this socket yet.
        Ok(Box::new(stream))
    }
}
pub struct Policy{routes:Vec<RouteGroup>,slots:Arc<Semaphore>,connect:Duration,total:Duration,upload:usize,download:u64}
fn valid_prefix(p:&str)->bool{
    p.len()<=512&&p.ends_with('/')&&p.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'/'|b'_'|b'-'))&&crate::routing::normalize(p).as_deref()==Some(p)
}
fn valid_host(s:&str)->bool{
    !s.is_empty()&&s.len()<=253&&s.split('.').all(|p|!p.is_empty()&&p.len()<=63&&!p.starts_with('-')&&!p.ends_with('-')&&p.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'-'))
}
fn valid_remote(address:SocketAddr)->bool{
    if address.port()==0{return false}
    match address.ip(){
        IpAddr::V4(ip)=>{let [a,b,_,_]=ip.octets();a!=0&&a!=127&&a<224&&!(a==169&&b==254)},
        IpAddr::V6(ip)=>{let first=ip.segments()[0];(first&0xe000==0x2000||first&0xfe00==0xfc00)&&matches!(address,SocketAddr::V6(v) if v.scope_id()==0&&v.flowinfo()==0)},
    }
}
#[derive(Clone)]
struct WebSocket{total:Duration,idle:Duration,origins:Vec<HeaderValue>}
fn websocket_config(total:Option<u64>,idle:Option<u64>,origins:Vec<String>)->Result<Option<WebSocket>,&'static str>{
    let Some(total)=total else{if idle.is_some()||!origins.is_empty(){return Err("WebSocket options require websocket_max_duration_ms")}return Ok(None)};
    let idle=idle.unwrap_or(30000);
    if !(1000..=86400000).contains(&total)||!(100..=300000).contains(&idle)||idle>total||origins.len()>32{return Err("invalid WebSocket limits")}
    let mut allowed=Vec::new();
    for origin in origins{
        let uri:Uri=origin.parse().map_err(|_|"invalid WebSocket origin")?;
        if origin.len()>512||!matches!(uri.scheme_str(),Some("http"|"https"))||uri.authority().is_none()||origin.contains('@')||origin.contains('?')||origin.contains('#')||origin.ends_with('/')||uri.path_and_query().is_some_and(|p|p.as_str()!="/"){return Err("invalid WebSocket origin")}
        let value=HeaderValue::from_str(&origin).map_err(|_|"invalid WebSocket origin")?;
        if allowed.contains(&value){return Err("duplicate WebSocket origin")}
        allowed.push(value);
    }
    Ok(Some(WebSocket{total:Duration::from_millis(total),idle:Duration::from_millis(idle),origins:allowed}))
}
fn compile_endpoint(r:UpstreamConfig,base:&Path,app:&Path,listen:SocketAddr,remote:&HashSet<SocketAddr>)->Result<(SocketAddr,HeaderValue,Option<(Arc<rustls::ClientConfig>,rustls::pki_types::ServerName<'static>)>),Box<dyn std::error::Error>>{
            // Literal endpoints only, no DNS lookup or request-selected target.
            // Remote addresses require explicit exact allowlist membership and TLS.
            let local=r.address.ip().is_loopback();
            let allowed=if local{r.address.port()>=1024}else{r.tls&&remote.contains(&r.address)&&(r.address.port()==443||r.address.port()>=1024)};
            if !allowed||
                r.address.port()==listen.port()||!valid_host(&r.host){return Err("invalid proxy prefix, pinned upstream or host".into())}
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
    let port=if r.tls{443}else{80};
    let host=if r.address.port()==port{r.host}else{format!("{}:{}",r.host,r.address.port())};
    Ok((r.address,HeaderValue::from_str(&host)?,tls))
}
impl Config{
    pub fn compile(self,base:&Path,app:&Path,listen:SocketAddr)->Result<Policy,Box<dyn std::error::Error>>{
        if self.routes.is_empty()||self.routes.len()>32||!(1..=128).contains(&self.max_inflight)||
            !(100..=10000).contains(&self.connect_timeout_ms)||!(1000..=300000).contains(&self.timeout_ms)||
            self.connect_timeout_ms>self.timeout_ms||!(1..=16).contains(&self.max_request_mib)||
            !(1..=1024).contains(&self.max_response_mib)||self.pool_idle_per_route>8||!(1000..=60000).contains(&self.pool_idle_timeout_ms){return Err("invalid proxy limits".into())}
        let remote:HashSet<_>=self.allowed_remote.iter().copied().collect();
        if remote.len()!=self.allowed_remote.len()||remote.len()>32||remote.iter().any(|a|!valid_remote(*a)){return Err("invalid remote upstream allowlist".into())}
        let mut seen=HashSet::new();let mut routes=Vec::new();let mut endpoint_count=0;
        for r in self.routes{
            if !valid_prefix(&r.prefix)||!seen.insert(r.prefix.clone()){return Err("invalid or duplicate proxy prefix".into())}
            let is_group=!r.upstreams.is_empty();
            let endpoints=if is_group{
                if r.address.is_some()||r.host.is_some()||r.tls.is_some()||r.ca_file.is_some(){return Err("proxy group cannot mix singular endpoint fields".into())}
                r.upstreams
            }else{
                if r.balance.is_some()||r.max_fails.is_some()||r.fail_timeout_ms.is_some()||!r.failure_statuses.is_empty(){return Err("balancing options require upstreams".into())}
                vec![UpstreamConfig{address:r.address.ok_or("proxy address required")?,host:r.host.ok_or("proxy host required")?,tls:r.tls.unwrap_or(false),ca_file:r.ca_file,weight:1}]
            };
            let weights:Vec<_>=endpoints.iter().map(|e|e.weight).collect();
            let balance=if is_group{Some(Balance::new(r.balance.unwrap_or(Mode::RoundRobin),&weights,r.max_fails.unwrap_or(2),Duration::from_millis(r.fail_timeout_ms.unwrap_or(10000)))?)}else{None};
            if r.failure_statuses.iter().any(|s|!matches!(s,502|503|504))||r.failure_statuses.iter().collect::<HashSet<_>>().len()!=r.failure_statuses.len(){return Err("invalid passive failure statuses".into())}
            let mut addresses=HashSet::new();
            if endpoints.iter().any(|e|!addresses.insert(e.address)){return Err("duplicate upstream endpoint".into())}
            endpoint_count+=endpoints.len();
            if endpoint_count>64{return Err("too many proxy upstream endpoints".into())}
            let sse=match (r.sse_max_duration_ms,r.sse_idle_timeout_ms){
                (None,None)=>None,
                (Some(total),idle)=>{
                    let idle=idle.unwrap_or(15000);
                    if !(1000..=3600000).contains(&total)||!(100..=120000).contains(&idle)||idle>total{return Err("invalid SSE timeout limits".into())}
                    Some((Duration::from_millis(total),Duration::from_millis(idle)))
                },
                (None,Some(_))=>return Err("SSE idle timeout requires sse_max_duration_ms".into()),
            };
            let websocket=websocket_config(r.websocket_max_duration_ms,r.websocket_idle_timeout_ms,r.websocket_origins)?;
            let mut members=Vec::new();
            for e in endpoints{
                let (address,host,tls)=compile_endpoint(e,base,app,listen,&remote)?;
                members.push(Route{prefix:r.prefix.clone(),address,host,tls,forward_authorization:r.forward_authorization,stream_upload:r.stream_upload,sse,websocket:websocket.clone(),pool:Arc::new(Pool{max:self.pool_idle_per_route,idle_for:Duration::from_millis(self.pool_idle_timeout_ms),idle:Mutex::new(Vec::new())}),
                    #[cfg(feature="experimental-ci-snapshot-bridge")]
                    fixture_peer:None,
                });
            }
            routes.push(RouteGroup{prefix:r.prefix,members,balance,failure_statuses:r.failure_statuses});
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
            matches!(n,"x-real-ip"|"true-client-ip"|"x-request-id")||crate::private_delivery::is_control(n)||
            n.starts_with("sec-websocket-")||(n=="authorization"&&!route.forward_authorization){continue}
        result.append(name.clone(),value.clone());
    }
    result.insert(header::HOST,route.host.clone());
    result.insert("x-forwarded-for",HeaderValue::from_str(&ip.to_string()).map_err(|_|())?);
    result.insert("x-forwarded-proto",HeaderValue::from_static(if https{"https"}else{"http"}));
    if let Some(id)=id{result.insert("x-request-id",HeaderValue::from_str(id).map_err(|_|())?);}
    if route.pool.max==0{result.insert(header::CONNECTION,HeaderValue::from_static("close"));}
    Ok(result)
}
fn response_headers(headers:&mut HeaderMap)->Result<(),()>{
    let names=nominated(headers)?;
    for name in names{headers.remove(name);}
    let remove:Vec<_>=headers.keys().filter(|name|forbidden(name.as_str())||crate::private_delivery::is_control(name.as_str())).cloned().collect();
    for name in remove{headers.remove(name);}
    Ok(())
}
fn mark_failure(s:&mut Option<Selection>){if let Some(s)=s{s.failure();}}
fn mark_success(s:&mut Option<Selection>){if let Some(s)=s{s.success();}}
fn failure(status:StatusCode,message:&'static str)->Response<Body>{
    Response::builder().status(status).header(header::CACHE_CONTROL,"no-store").body(Body::from(message)).unwrap()
}
trait Io:AsyncRead+AsyncWrite+Unpin+Send{}
impl<T:AsyncRead+AsyncWrite+Unpin+Send> Io for T{}
struct ConnectionGuard(JoinHandle<()>);
impl Drop for ConnectionGuard{fn drop(&mut self){self.0.abort();}}
struct Connection{sender:hyper::client::conn::http1::SendRequest<Body>,_driver:ConnectionGuard}
struct Idle{connection:Connection,expires:Instant}
struct Pool{max:usize,idle_for:Duration,idle:Mutex<Vec<Idle>>}
impl Pool{
    fn prune(&self){
        if let Ok(mut idle)=self.idle.lock(){let now=Instant::now();idle.retain(|e|e.expires>now&&!e.connection.sender.is_closed());}
    }
    fn clear(&self){if let Ok(mut idle)=self.idle.lock(){idle.clear();}}
    fn take(&self)->Option<Connection>{
        let mut idle=self.idle.lock().ok()?;
        while let Some(e)=idle.pop(){
            if e.expires>Instant::now()&&!e.connection.sender.is_closed(){return Some(e.connection)}
        }
        None
    }
    fn put(&self,connection:Connection){
        if self.max==0||connection.sender.is_closed(){return}
        if let Ok(mut idle)=self.idle.lock(){
            let now=Instant::now();idle.retain(|e|e.expires>now&&!e.connection.sender.is_closed());
            if idle.len()<self.max{idle.push(Idle{connection,expires:now+self.idle_for});}
        }
    }
}
const UP_PENDING:u8=0;
const UP_COMPLETE:u8=1;
const UP_LIMIT:u8=2;
const UP_TIMEOUT:u8=3;
const UP_ERROR:u8=4;
struct Upload{inner:Body,state:Arc<AtomicU8>,deadline:Pin<Box<Sleep>>,left:u64,ended:bool}
impl HttpBody for Upload{
    type Data=Bytes;type Error=io::Error;
    fn poll_frame(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<Option<Result<Frame<Bytes>,Self::Error>>>{
        let this=self.get_mut();
        if this.ended{return Poll::Ready(None)}
        if this.deadline.as_mut().poll(cx).is_ready(){
            this.state.store(UP_TIMEOUT,Ordering::Release);this.ended=true;
            return Poll::Ready(Some(Err(io::Error::new(io::ErrorKind::TimedOut,"upload deadline"))))
        }
        loop{match Pin::new(&mut this.inner).poll_frame(cx){
            Poll::Ready(Some(Ok(frame)))=>match frame.into_data(){
                Ok(data)=>{
                    if data.len() as u64>this.left{
                        this.state.store(UP_LIMIT,Ordering::Release);this.ended=true;
                        return Poll::Ready(Some(Err(io::Error::other("upload body limit"))))
                    }
                    this.left-=data.len() as u64;
                    if this.inner.is_end_stream(){this.state.store(UP_COMPLETE,Ordering::Release);this.ended=true;}
                    return Poll::Ready(Some(Ok(Frame::data(data))))
                },Err(_)=>continue
            },
            Poll::Ready(Some(Err(_)))=>{
                this.state.store(UP_ERROR,Ordering::Release);this.ended=true;
                return Poll::Ready(Some(Err(io::Error::other("upload body failed"))))
            },
            Poll::Ready(None)=>{this.state.store(UP_COMPLETE,Ordering::Release);this.ended=true;return Poll::Ready(None)},
            Poll::Pending=>return Poll::Pending,
        }}
    }
    fn is_end_stream(&self)->bool{self.ended}
    fn size_hint(&self)->SizeHint{self.inner.size_hint()}
}
fn upload_failure(state:u8)->Option<(StatusCode,&'static str)>{
    match state{UP_LIMIT=>Some((StatusCode::PAYLOAD_TOO_LARGE,"Proxy request body limit")),UP_TIMEOUT=>Some((StatusCode::REQUEST_TIMEOUT,"Proxy upload timeout")),UP_ERROR=>Some((StatusCode::BAD_REQUEST,"Proxy request body failed")),_=>None}
}
struct Download{inner:hyper::body::Incoming,connection:Option<Connection>,pool:Arc<Pool>,upload:Arc<AtomicU8>,_permit:OwnedSemaphorePermit,deadline:Pin<Box<Sleep>>,idle:Option<(Duration,Pin<Box<Sleep>>)>,left:u64,ended:bool,reusable:bool}
impl Download{
    fn finish(&mut self,success:bool){
        self.ended=true;
        if let Some(connection)=self.connection.take(){
            if success&&self.reusable&&self.upload.load(Ordering::Acquire)==UP_COMPLETE{self.pool.put(connection)}
        }
    }
}
impl HttpBody for Download{
    type Data=Bytes;type Error=io::Error;
    fn poll_frame(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<Option<Result<Frame<Bytes>,Self::Error>>>{
        let this=self.get_mut();
        if this.ended{return Poll::Ready(None)}
        if this.deadline.as_mut().poll(cx).is_ready(){
            this.finish(false);return Poll::Ready(Some(Err(io::Error::new(io::ErrorKind::TimedOut,"upstream deadline"))))
        }
        if this.idle.as_mut().is_some_and(|(_,timer)|timer.as_mut().poll(cx).is_ready()){
            this.finish(false);return Poll::Ready(Some(Err(io::Error::new(io::ErrorKind::TimedOut,"upstream event idle timeout"))))
        }
        loop{match Pin::new(&mut this.inner).poll_frame(cx){
            Poll::Ready(Some(Ok(frame)))=>match frame.into_data(){
                Ok(bytes)=>{
                    if bytes.len() as u64>this.left{this.finish(false);return Poll::Ready(Some(Err(io::Error::other("upstream body limit"))))}
                    this.left-=bytes.len() as u64;
                    if !bytes.is_empty(){if let Some((duration,timer))=&mut this.idle{timer.as_mut().reset(Instant::now()+*duration);}}
                    if this.inner.is_end_stream(){this.finish(true)}
                    return Poll::Ready(Some(Ok(Frame::data(bytes))))
                },Err(_)=>{if this.inner.is_end_stream(){this.finish(true);return Poll::Ready(None)}}
            },
            Poll::Ready(Some(Err(_)))=>{this.finish(false);return Poll::Ready(Some(Err(io::Error::other("upstream body failed"))))},
            Poll::Ready(None)=>{this.finish(true);return Poll::Ready(None)},
            Poll::Pending=>return Poll::Pending,
        }}
    }
    fn is_end_stream(&self)->bool{self.ended}
    fn size_hint(&self)->SizeHint{self.inner.size_hint()}
}
async fn connect(route:&Route,connect_timeout:Duration,deadline:Instant)->Result<Connection,Response<Body>>{
    let socket=match timeout_at(deadline,timeout(connect_timeout,async{
        #[cfg(feature="experimental-ci-snapshot-bridge")]
        if let Some(peer)=&route.fixture_peer{return peer.connect().await}
        let stream=TcpStream::connect(route.address).await?;
        stream.set_nodelay(true)?;
        let io:Box<dyn Io>=if let Some((config,name))=&route.tls{
            Box::new(tokio_rustls::TlsConnector::from(config.clone()).connect(name.clone(),stream).await?)
        }else{Box::new(stream)};
        Ok::<_,io::Error>(io)
    })).await{
        Ok(Ok(Ok(io)))=>io,Ok(Ok(Err(_)))=>return Err(failure(StatusCode::BAD_GATEWAY,"Upstream unavailable")),
        _=>return Err(failure(StatusCode::GATEWAY_TIMEOUT,"Upstream connect timeout"))
    };
    let mut builder=hyper::client::conn::http1::Builder::new();
    builder.max_headers(100).max_buf_size(65536);
    let (sender,connection)=match timeout_at(deadline,builder.handshake(TokioIo::new(socket))).await{
        Ok(Ok(pair))=>pair,Ok(Err(_))=>return Err(failure(StatusCode::BAD_GATEWAY,"Upstream handshake failed")),
        Err(_)=>return Err(failure(StatusCode::GATEWAY_TIMEOUT,"Upstream handshake timeout"))
    };
    Ok(Connection{sender,_driver:ConnectionGuard(tokio::spawn(async move{let _=connection.with_upgrades().await;}))})
}
fn one<'a>(h:&'a HeaderMap,name:&str)->Option<&'a HeaderValue>{
    let mut values=h.get_all(name).iter();let value=values.next()?;
    if values.next().is_some(){None}else{Some(value)}
}
fn connection_upgrade(h:&HeaderMap)->bool{
    h.get_all(header::CONNECTION).iter().any(|v|v.to_str().is_ok_and(|s|s.split(',').any(|n|n.trim().eq_ignore_ascii_case("upgrade"))))
}
fn ws_protocols(h:&HeaderMap)->Result<Vec<String>,()>{
    let mut result=Vec::new();
    for value in h.get_all("sec-websocket-protocol"){
        for token in value.to_str().map_err(|_|())?.split(','){
            let token=token.trim();
            if token.is_empty()||token.len()>128||HeaderName::from_bytes(token.as_bytes()).is_err()||result.len()>=16||result.iter().any(|v|v==token){return Err(())}
            result.push(token.to_owned());
        }
    }
    Ok(result)
}
fn ws_accept(key:&HeaderValue)->Option<HeaderValue>{
    use base64::{Engine,engine::general_purpose::STANDARD};
    use sha1::{Sha1,Digest};
    let bytes=key.as_bytes();
    if bytes.len()!=24||STANDARD.decode(bytes).ok()?.len()!=16{return None}
    let mut hash=Sha1::new();hash.update(bytes);hash.update(b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11");
    HeaderValue::from_str(&STANDARD.encode(hash.finalize())).ok()
}
async fn pump<R:AsyncRead+Unpin,W:AsyncWrite+Unpin>(mut reader:R,mut writer:W,activity:tokio::sync::watch::Sender<()>)->io::Result<()>{
    use tokio::io::{AsyncReadExt,AsyncWriteExt};
    let mut buf=[0u8;8192];
    loop{
        let n=reader.read(&mut buf).await?;
        if n==0{return writer.shutdown().await}
        activity.send_replace(());
        writer.write_all(&buf[..n]).await?;
        activity.send_replace(());
    }
}
async fn tunnel(client:hyper::upgrade::Upgraded,server:hyper::upgrade::Upgraded,idle:Duration,total:Duration){
    let (cr,cw)=tokio::io::split(TokioIo::new(client));
    let (sr,sw)=tokio::io::split(TokioIo::new(server));
    let (activity,mut updates)=tokio::sync::watch::channel(());
    let activity2=activity.clone();
    let traffic=async move{let _=tokio::try_join!(pump(cr,sw,activity),pump(sr,cw,activity2));};
    tokio::pin!(traffic);
    let watchdog=async move{
        loop{if !matches!(timeout(idle,updates.changed()).await,Ok(Ok(()))){break}}
    };
    let _=timeout(total,async{tokio::select!{_=&mut traffic=>{},_=watchdog=>{}}}).await;
}
async fn websocket_forward(route:&Route,ws:&WebSocket,connect_timeout:Duration,deadline:Instant,permit:OwnedSemaphorePermit,uri:Uri,mut headers:HeaderMap,req:&mut Request,selected:&mut Option<Selection>,failure_statuses:&[u16])->Response<Body>{
    let h=req.headers();
    if req.method()!=Method::GET||req.version()!=Version::HTTP_11||
        !one(h,"upgrade").is_some_and(|v|v.as_bytes().eq_ignore_ascii_case(b"websocket"))||
        !connection_upgrade(h)||!one(h,"sec-websocket-version").is_some_and(|v|v=="13")||
        h.contains_key(header::TRANSFER_ENCODING)||req.body().size_hint().exact()!=Some(0)||
        h.get_all("origin").iter().count()>1{return failure(StatusCode::BAD_REQUEST,"Invalid WebSocket handshake")}
    let Ok(names)=nominated(h)else{return failure(StatusCode::BAD_REQUEST,"Invalid WebSocket headers")};
    if names.iter().any(|n|n.as_str().starts_with("sec-websocket-")||n.as_str()=="origin"){return failure(StatusCode::BAD_REQUEST,"Invalid WebSocket nominated headers")}
    if h.get("origin").is_some_and(|origin|!ws.origins.contains(origin)){return failure(StatusCode::FORBIDDEN,"WebSocket origin denied")}
    let Some(key)=one(h,"sec-websocket-key").cloned()else{return failure(StatusCode::BAD_REQUEST,"Invalid WebSocket key")};
    let Some(expected)=ws_accept(&key)else{return failure(StatusCode::BAD_REQUEST,"Invalid WebSocket key")};
    let Ok(protocols)=ws_protocols(h)else{return failure(StatusCode::BAD_REQUEST,"Invalid WebSocket protocols")};
    if req.extensions().get::<hyper::upgrade::OnUpgrade>().is_none(){return failure(StatusCode::BAD_REQUEST,"WebSocket upgrade unavailable")}
    let client=hyper::upgrade::on(&mut *req);
    let lease=req.extensions().get::<crate::request_limit::RequestLease>().cloned();
    headers.insert(header::CONNECTION,HeaderValue::from_static("upgrade"));
    headers.insert(header::UPGRADE,HeaderValue::from_static("websocket"));
    headers.insert("sec-websocket-key",key);
    headers.insert("sec-websocket-version",HeaderValue::from_static("13"));
    if !protocols.is_empty(){headers.insert("sec-websocket-protocol",HeaderValue::from_str(&protocols.join(", ")).expect("validated protocols"));}
    // Fresh connection only: never upgrade a pooled socket. No extension negotiation.
    let mut connection=match connect(route,connect_timeout,deadline).await{Ok(c)=>c,Err(r)=>{mark_failure(selected);return r}};
    let mut outgoing=Request::new(Body::empty());
    *outgoing.method_mut()=Method::GET;*outgoing.uri_mut()=uri;*outgoing.version_mut()=Version::HTTP_11;*outgoing.headers_mut()=headers;
    let mut response=match timeout_at(deadline,connection.sender.send_request(outgoing)).await{
        Ok(Ok(r))=>r,Ok(Err(_))=>{mark_failure(selected);return failure(StatusCode::BAD_GATEWAY,"WebSocket upstream failed")},
        Err(_)=>{mark_failure(selected);return failure(StatusCode::GATEWAY_TIMEOUT,"WebSocket upstream timeout")}
    };
    let h=response.headers();
    if response.status()!=StatusCode::SWITCHING_PROTOCOLS||response.version()!=Version::HTTP_11||
        !one(h,"upgrade").is_some_and(|v|v.as_bytes().eq_ignore_ascii_case(b"websocket"))||!connection_upgrade(h)||
        one(h,"sec-websocket-accept")!=Some(&expected)||h.contains_key("sec-websocket-extensions")||
        h.contains_key(header::TRANSFER_ENCODING)||h.contains_key(header::CONTENT_LENGTH){
        // Valid HTTP refusal is application policy, not necessarily a failed member.
        if response.status()==StatusCode::SWITCHING_PROTOCOLS||failure_statuses.contains(&response.status().as_u16()){mark_failure(selected)}else{mark_success(selected)}
        return failure(StatusCode::BAD_GATEWAY,"Invalid WebSocket upstream handshake")
    }
    let Ok(protocol)=ws_protocols(h)else{mark_failure(selected);return failure(StatusCode::BAD_GATEWAY,"Invalid WebSocket upstream protocol")};
    if protocol.len()>1||protocol.first().is_some_and(|v|!protocols.contains(v)){mark_failure(selected);return failure(StatusCode::BAD_GATEWAY,"Invalid WebSocket upstream protocol")}
    let Ok(names)=nominated(h)else{mark_failure(selected);return failure(StatusCode::BAD_GATEWAY,"Invalid WebSocket upstream headers")};
    if names.iter().any(|n|n.as_str().starts_with("sec-websocket-")){mark_failure(selected);return failure(StatusCode::BAD_GATEWAY,"Invalid WebSocket upstream headers")}
    let server=hyper::upgrade::on(&mut response);
    let (mut parts,_)=response.into_parts();
    if response_headers(&mut parts.headers).is_err(){mark_failure(selected);return failure(StatusCode::BAD_GATEWAY,"Invalid WebSocket upstream headers")}
    parts.headers.insert(header::CONNECTION,HeaderValue::from_static("upgrade"));
    parts.headers.insert(header::UPGRADE,HeaderValue::from_static("websocket"));
    parts.headers.insert(header::CACHE_CONTROL,HeaderValue::from_static("no-store"));
    parts.headers.remove(header::EXPIRES);
    mark_success(selected);
    let (idle,total)=(ws.idle,ws.total);
    tokio::spawn(async move{
        let (_permit,_lease,_connection)=(permit,lease,connection);
        if let Ok((Ok(client),Ok(server)))=timeout_at(deadline,async{tokio::join!(client,server)}).await{
            tunnel(client,server,idle,total).await;
        }
    });
    let mut response=Response::from_parts(parts,Body::empty());
    response.extensions_mut().insert(crate::response_policy::ApplicationResponse);
    response
}
impl Policy{
    pub fn start_reaper(&self){
        let pools:Vec<_>=self.routes.iter().flat_map(|g|g.members.iter()).filter(|r|r.pool.max!=0).map(|r|Arc::downgrade(&r.pool)).collect();
        if pools.is_empty(){return}
        tokio::spawn(async move{loop{
            tokio::time::sleep(Duration::from_secs(1)).await;
            let mut live=false;for p in &pools{if let Some(p)=p.upgrade(){p.prune();live=true;}}
            if !live{break}
        }});
    }
    pub fn has_websocket(&self)->bool{self.routes.iter().any(|g|g.members[0].websocket.is_some())}
    #[cfg(feature="experimental-ci-snapshot-bridge")]
    pub(crate) fn fixture_worker_port(&self,prefix:&str)->Option<u16>{
        let [group]=self.routes.as_slice() else{return None};
        let [member]=group.members.as_slice() else{return None};
        (matches!(prefix,"/probe/"|"/__sandbox/")&&group.prefix==prefix&&group.balance.is_none()&&member.pool.max==0&&
         member.address.ip()==std::net::IpAddr::V4(std::net::Ipv4Addr::LOCALHOST)&&
         member.tls.is_none()&&member.websocket.is_none()).then_some(member.address.port())
    }
    #[cfg(feature="experimental-ci-snapshot-bridge")]
    pub(crate) fn bind_fixture_peer(&mut self,path:PathBuf,pid:u32,prefix:&str)->io::Result<()>{
        use std::os::{fd::{FromRawFd,OwnedFd},unix::fs::{FileTypeExt,MetadataExt}};
        if self.fixture_worker_port(prefix).is_none(){return Err(io::Error::other("missing fixed fixture route"))}
        let parent=path.parent().filter(|p|p.is_absolute()).ok_or_else(||io::Error::other("invalid fixture socket path"))?;
        let uid=unsafe{libc::geteuid()};
        let m=std::fs::symlink_metadata(parent)?;
        let socket=std::fs::symlink_metadata(&path)?;
        if !m.is_dir()||m.uid()!=uid||m.mode()&0o777!=0o700||std::fs::canonicalize(parent)?!=parent||
            !socket.file_type().is_socket()||socket.uid()!=uid{
            return Err(io::Error::other("fixture socket is not private"))
        }
        let pid=i32::try_from(pid).ok().filter(|n|*n>0).ok_or_else(||io::Error::other("invalid fixture worker process"))?;
        let fd=unsafe{libc::syscall(libc::SYS_pidfd_open,pid,0)};
        if fd<0{return Err(io::Error::last_os_error())}
        let life=unsafe{OwnedFd::from_raw_fd(fd as std::os::fd::RawFd)};
        self.routes[0].members[0].fixture_peer=Some(FixturePeer{path,pid,uid,gid:unsafe{libc::getegid()},life});
        Ok(())
    }
    pub fn matches(&self,path:&str)->bool{self.routes.iter().any(|r|path.starts_with(&r.prefix))}
    // Keep the opt-in proxy's substantial async state (TLS, upload, pooling,
    // upgrade) out of the common router future. Allocation happens only after
    // a proxy route matches; PHP/static requests never construct this future.
    #[inline(never)]
    pub fn forward<'a>(&'a self,path:&'a str,target:&'a str,req:Request,ip:IpAddr,https:bool,id:Option<&'a str>,allow_auth:bool)->Pin<Box<dyn Future<Output=Response<Body>>+Send+'a>>{
        Box::pin(self.forward_inner(path,target,req,ip,https,id,allow_auth))
    }
    async fn forward_inner(&self,path:&str,target:&str,mut req:Request,ip:IpAddr,https:bool,id:Option<&str>,allow_auth:bool)->Response<Body>{
        let Some(group)=self.routes.iter().find(|r|path.starts_with(&r.prefix))else{return failure(StatusCode::NOT_FOUND,"Proxy route not found")};
        if matches!(*req.method(),Method::CONNECT|Method::TRACE)||req.headers().contains_key(header::EXPECT){
            return failure(StatusCode::BAD_REQUEST,"Unsupported proxy request")
        }
        let Ok(uri)=target.parse::<Uri>()else{return failure(StatusCode::BAD_REQUEST,"Invalid proxy target")};
        if uri.scheme().is_some()||uri.authority().is_some()||!uri.path().starts_with('/')||target.len()>16384{return failure(StatusCode::BAD_REQUEST,"Invalid proxy target")}
        let mut selected=match &group.balance{
            None=>None,
            Some(b)=>match b.select(){Some(s)=>Some(s),None=>{let mut r=failure(StatusCode::SERVICE_UNAVAILABLE,"No healthy upstream");r.headers_mut().insert(header::RETRY_AFTER,HeaderValue::from_static("1"));return r}},
        };
        let route=&group.members[selected.as_ref().map_or(0,Selection::index)];
        let Ok(mut headers)=request_headers(req.headers(),route,ip,https,id)else{return failure(StatusCode::BAD_REQUEST,"Invalid proxy headers")};
        if !allow_auth{headers.remove(header::AUTHORIZATION);}
        let Ok(permit)=self.slots.clone().try_acquire_owned()else{return failure(StatusCode::SERVICE_UNAVAILABLE,"Proxy admission limit")};
        let deadline=Instant::now()+self.total;
        let method=req.method().clone();
        if req.headers().contains_key(header::UPGRADE){
            let Some(ws)=&route.websocket else{return failure(StatusCode::BAD_REQUEST,"WebSocket disabled")};
            return websocket_forward(route,ws,self.connect,deadline,permit,uri,headers,&mut req,&mut selected,&group.failure_statuses).await
        }
        if req.body().size_hint().lower()>self.upload as u64||
            req.headers().get(header::CONTENT_LENGTH).and_then(|v|v.to_str().ok()).and_then(|v|v.parse::<u64>().ok()).is_some_and(|n|n>self.upload as u64){
            return failure(StatusCode::PAYLOAD_TOO_LARGE,"Proxy request body limit")
        }
        let upload=Arc::new(AtomicU8::new(UP_PENDING));
        let body=if route.stream_upload{
            let inner=req.into_body();
            if inner.is_end_stream()||inner.size_hint().exact()==Some(0){upload.store(UP_COMPLETE,Ordering::Release);Body::empty()}else{
                Body::new(Upload{inner,state:upload.clone(),deadline:Box::pin(tokio::time::sleep_until(deadline)),left:self.upload as u64,ended:false})
            }
        }else{
            match timeout_at(deadline,axum::body::to_bytes(req.into_body(),self.upload)).await{
                Ok(Ok(body))=>{upload.store(UP_COMPLETE,Ordering::Release);Body::from(body)},
                Ok(Err(_))=>return failure(StatusCode::PAYLOAD_TOO_LARGE,"Proxy request body limit"),
                Err(_)=>return failure(StatusCode::REQUEST_TIMEOUT,"Proxy upload timeout")
            }
        };
        // A stale pooled sender may be replaced ONLY before send_request.
        // Never replay once any request may have reached the upstream.
        let probe=selected.as_ref().is_some_and(Selection::is_probe);
        if probe{route.pool.clear();}
        let mut connection=loop{
            if let Some(mut c)=if probe{None}else{route.pool.take()}{
                match timeout_at(deadline,c.sender.ready()).await{
                    Ok(Ok(()))=>break c,
                    Ok(Err(_))=>continue,
                    Err(_)=>{mark_failure(&mut selected);return failure(StatusCode::GATEWAY_TIMEOUT,"Upstream ready timeout")}
                }
            }
            match connect(route,self.connect,deadline).await{Ok(c)=>break c,Err(response)=>{mark_failure(&mut selected);return response}}
        };
        let mut outgoing=Request::new(body);
        *outgoing.method_mut()=method.clone();*outgoing.uri_mut()=uri;*outgoing.version_mut()=Version::HTTP_11;*outgoing.headers_mut()=headers;
        let result=timeout_at(deadline,connection.sender.send_request(outgoing)).await;
        if let Some((status,message))=upload_failure(upload.load(Ordering::Acquire)){return failure(status,message)}
        let response=match result{
            Ok(Ok(response))=>response,Ok(Err(_))=>{if upload.load(Ordering::Acquire)==UP_COMPLETE{mark_failure(&mut selected)}return failure(StatusCode::BAD_GATEWAY,"Upstream response failed")},
            Err(_)=>{if upload.load(Ordering::Acquire)==UP_COMPLETE{mark_failure(&mut selected)}return failure(StatusCode::GATEWAY_TIMEOUT,"Upstream response timeout")}
        };
        let (mut parts,inner)=response.into_parts();
        let close=parts.headers.get_all(header::CONNECTION).iter().any(|v|v.to_str().map_or(true,|s|s.split(',').any(|n|n.trim().eq_ignore_ascii_case("close"))));
        let sse=if method==Method::GET&&parts.status==StatusCode::OK&&parts.headers.get(header::CONTENT_TYPE).and_then(|v|v.to_str().ok()).is_some_and(|v|v.split(';').next().is_some_and(|s|s.trim().eq_ignore_ascii_case("text/event-stream"))){route.sse}else{None};
        let failed_status=group.failure_statuses.contains(&parts.status.as_u16());
        let reusable=route.pool.max!=0&&parts.version==Version::HTTP_11&&!close&&sse.is_none()&&!failed_status;
        if parts.status.is_informational()||response_headers(&mut parts.headers).is_err(){mark_failure(&mut selected);return failure(StatusCode::BAD_GATEWAY,"Invalid upstream response")}
        if sse.is_some(){parts.headers.insert(header::CACHE_CONTROL,HeaderValue::from_static("no-store"));parts.headers.remove(header::EXPIRES);}
        let bodyless=method==Method::HEAD||matches!(parts.status.as_u16(),204|304);
        if !bodyless&&inner.size_hint().upper().is_some_and(|n|n>self.download){return failure(StatusCode::BAD_GATEWAY,"Upstream body limit")}
        if failed_status{route.pool.clear();mark_failure(&mut selected)}else{mark_success(&mut selected)}
        let body=if bodyless||inner.is_end_stream(){
            if reusable&&inner.is_end_stream()&&upload.load(Ordering::Acquire)==UP_COMPLETE{route.pool.put(connection)}
            Body::empty()
        }else{
            let (deadline,idle)=match sse{Some((total,idle))=>{let now=Instant::now();(now+total,Some((idle,Box::pin(tokio::time::sleep_until(now+idle)))))},None=>(deadline,None)};
            Body::new(Download{inner,connection:Some(connection),pool:route.pool.clone(),upload,_permit:permit,deadline:Box::pin(tokio::time::sleep_until(deadline)),idle,left:self.download,ended:false,reusable})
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
    #[test]fn pinned_remote_boundary(){
        for a in ["169.254.169.254:443","0.0.0.0:443","127.0.0.1:443","224.1.1.1:443","255.255.255.255:443","[::ffff:169.254.169.254]:443","[fe80::1]:443","[::]:443","[::1]:443"]{
            assert!(!valid_remote(a.parse().unwrap()),"{a}");
        }
        for a in ["192.0.2.1:443","10.0.0.1:8443","[2001:db8::1]:443","[fd00::1]:8443"]{assert!(valid_remote(a.parse().unwrap()),"{a}");}
    }
    #[test]fn websocket_handshake_validation(){
        assert_eq!(ws_accept(&HeaderValue::from_static("dGhlIHNhbXBsZSBub25jZQ==")).unwrap(),"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=");
        assert!(ws_accept(&HeaderValue::from_static("bad")).is_none());
        assert!(websocket_config(Some(1000),Some(1001),vec![]).is_err());
        assert!(websocket_config(None,None,vec!["https://example.test".into()]).is_err());
        assert!(websocket_config(Some(1000),Some(500),vec!["https://example.test/".into()]).is_err());
        let mut h=HeaderMap::new();
        h.insert("sec-websocket-protocol",HeaderValue::from_static("chat, chat"));assert!(ws_protocols(&h).is_err());
    }
    #[test]fn proxy_future_is_indirect(){
        let policy=Policy{routes:Vec::new(),slots:Arc::new(Semaphore::new(1)),connect:Duration::from_secs(1),total:Duration::from_secs(1),upload:1024,download:1024};
        let future=policy.forward("/","/",Request::new(Body::empty()),"127.0.0.1".parse().unwrap(),false,None,false);
        assert_eq!(std::mem::size_of_val(&future),2*std::mem::size_of::<usize>());
    }
    #[test]fn header_boundary(){
        let route=Route{prefix:"/".into(),address:"127.0.0.1:9000".parse().unwrap(),host:"backend.test:9000".parse().unwrap(),tls:None,forward_authorization:false,stream_upload:false,sse:None,websocket:None,pool:Arc::new(Pool{max:0,idle_for:Duration::from_secs(1),idle:Mutex::new(Vec::new())})};
        let mut h=HeaderMap::new();h.insert("connection","x-private".parse().unwrap());h.insert("x-private","secret".parse().unwrap());h.insert("x-forwarded-for","fake".parse().unwrap());h.insert("authorization","Bearer secret".parse().unwrap());
        let out=request_headers(&h,&route,"192.0.2.4".parse().unwrap(),true,None).unwrap();
        assert_eq!(out["x-forwarded-for"],"192.0.2.4");assert_eq!(out["x-forwarded-proto"],"https");assert_eq!(out["host"],"backend.test:9000");
        assert!(!out.contains_key("x-private")&&!out.contains_key("authorization"));
        h.insert("connection","host".parse().unwrap());assert!(request_headers(&h,&route,"192.0.2.4".parse().unwrap(),true,None).is_err());
    }
}
