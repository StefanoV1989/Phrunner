//! Worker-side TLS on the original client TCP connection. No TLS private
//! keys or application data pass through the master. Bounded pending handshakes.
use crate::handoff::{HandoffListener,HandoffPeer,valid_host};
use crate::connection_limit::{LimitedListener,LimitedIo};
use axum::{extract::connect_info::Connected,serve::{IncomingStream,Listener}};
use futures_util::stream::{FuturesUnordered,StreamExt};
use std::{future::Future,io,net::SocketAddr,pin::Pin,sync::Arc,time::Duration};
use tokio::{net::TcpStream,time::timeout};
use tokio_rustls::{server::TlsStream,TlsAcceptor};
type Pending=Pin<Box<dyn Future<Output=Option<(TlsStream<LimitedIo<TcpStream>>,SocketAddr)>>+Send>>;
pub struct TlsHandoffListener{
    inner:LimitedListener<HandoffListener>,
    acceptor:TlsAcceptor,
    hosts:Arc<Vec<String>>,
    pending:FuturesUnordered<Pending>,
}
impl TlsHandoffListener{
    pub fn new(inner:LimitedListener<HandoffListener>,config:Arc<rustls::ServerConfig>,hosts:Vec<String>)->Self{
        Self{inner,acceptor:TlsAcceptor::from(config),hosts:Arc::new(hosts),pending:FuturesUnordered::new()}
    }
}
impl Connected<IncomingStream<'_,TlsHandoffListener>> for HandoffPeer{
    fn connect_info(stream:IncomingStream<'_,TlsHandoffListener>)->Self{Self(*stream.remote_addr())}
}
impl Listener for TlsHandoffListener{
    type Io=TlsStream<LimitedIo<TcpStream>>;type Addr=SocketAddr;
    async fn accept(&mut self)->(Self::Io,Self::Addr){
        loop{
            tokio::select!{
                result=self.pending.next(),if !self.pending.is_empty()=>{
                    if let Some(Some(pair))=result{return pair}
                }
                (stream,peer)=self.inner.accept(),if self.pending.len()<128=>{
                    let acceptor=self.acceptor.clone();let hosts=self.hosts.clone();
                    self.pending.push(Box::pin(async move{
                        let stream=timeout(Duration::from_secs(5),acceptor.accept(stream)).await.ok()?.ok()?;
                        let sni=stream.get_ref().1.server_name()?;
                        if !valid_host(sni)||!hosts.iter().any(|h|h.eq_ignore_ascii_case(sni)){return None}
                        Some((stream,peer))
                    }));
                }
            }
        }
    }
    fn local_addr(&self)->io::Result<Self::Addr>{self.inner.local_addr()}
}


// Both ports deliver original sockets to the same worker. Actual local TCP
// endpoint, never HTTP headers, determines whether a TLS handshake is needed.
#[derive(Clone,Copy,Debug)]
pub struct DualPeer{pub peer:SocketAddr,pub local:SocketAddr,pub tls:bool}
pub enum DualIo{Plain(LimitedIo<TcpStream>),Tls(Box<TlsStream<LimitedIo<TcpStream>>>)}
impl tokio::io::AsyncRead for DualIo{
    fn poll_read(self:Pin<&mut Self>,cx:&mut std::task::Context<'_>,buf:&mut tokio::io::ReadBuf<'_>)->std::task::Poll<io::Result<()>>{
        match self.get_mut(){Self::Plain(s)=>Pin::new(s).poll_read(cx,buf),Self::Tls(s)=>Pin::new(s.as_mut()).poll_read(cx,buf)}
    }
}
impl tokio::io::AsyncWrite for DualIo{
    fn poll_write(self:Pin<&mut Self>,cx:&mut std::task::Context<'_>,buf:&[u8])->std::task::Poll<io::Result<usize>>{
        match self.get_mut(){Self::Plain(s)=>Pin::new(s).poll_write(cx,buf),Self::Tls(s)=>Pin::new(s.as_mut()).poll_write(cx,buf)}
    }
    fn poll_flush(self:Pin<&mut Self>,cx:&mut std::task::Context<'_>)->std::task::Poll<io::Result<()>>{
        match self.get_mut(){Self::Plain(s)=>Pin::new(s).poll_flush(cx),Self::Tls(s)=>Pin::new(s.as_mut()).poll_flush(cx)}
    }
    fn poll_shutdown(self:Pin<&mut Self>,cx:&mut std::task::Context<'_>)->std::task::Poll<io::Result<()>>{
        match self.get_mut(){Self::Plain(s)=>Pin::new(s).poll_shutdown(cx),Self::Tls(s)=>Pin::new(s.as_mut()).poll_shutdown(cx)}
    }
}
type DualPending=Pin<Box<dyn Future<Output=Option<(DualIo,DualPeer)>>+Send>>;
pub struct DualHandoffListener{
    inner:LimitedListener<HandoffListener>,acceptor:Option<TlsAcceptor>,hosts:Arc<Vec<String>>,
    http:SocketAddr,pending:FuturesUnordered<DualPending>,
}
impl DualHandoffListener{
    pub fn new(inner:LimitedListener<HandoffListener>,config:Arc<rustls::ServerConfig>,hosts:Vec<String>,http:SocketAddr)->Self{
        Self{inner,acceptor:Some(TlsAcceptor::from(config)),hosts:Arc::new(hosts),http,pending:FuturesUnordered::new()}
    }
}
impl Connected<IncomingStream<'_,DualHandoffListener>> for DualPeer{
    fn connect_info(stream:IncomingStream<'_,DualHandoffListener>)->Self{*stream.remote_addr()}
}
impl DualHandoffListener{
    pub fn pending(inner:LimitedListener<HandoffListener>,http:SocketAddr)->Self{
        Self{inner,acceptor:None,hosts:Arc::new(Vec::new()),http,pending:FuturesUnordered::new()}
    }
}
impl Listener for DualHandoffListener{
    type Io=DualIo;type Addr=DualPeer;
    async fn accept(&mut self)->(Self::Io,Self::Addr){
        loop{
            tokio::select!{
                result=self.pending.next(),if !self.pending.is_empty()=>{
                    if let Some(Some(pair))=result{return pair}
                }
                (stream,peer)=self.inner.accept(),if self.pending.len()<128=>{
                    let Ok(local)=stream.inner().local_addr()else{continue};
                    if local.port()==self.http.port(){
                        return (DualIo::Plain(stream),DualPeer{peer,local,tls:false})
                    }
                    let Some(acceptor)=self.acceptor.clone()else{continue};let hosts=self.hosts.clone();
                    self.pending.push(Box::pin(async move{
                        let stream=timeout(Duration::from_secs(5),acceptor.accept(stream)).await.ok()?.ok()?;
                        let sni=stream.get_ref().1.server_name()?;
                        if !valid_host(sni)||!hosts.iter().any(|h|h.eq_ignore_ascii_case(sni)){return None}
                        Some((DualIo::Tls(Box::new(stream)),DualPeer{peer,local,tls:true}))
                    }));
                }
            }
        }
    }
    fn local_addr(&self)->io::Result<Self::Addr>{
        let local=self.inner.local_addr()?;
        Ok(DualPeer{peer:local,local,tls:true})
    }
}
