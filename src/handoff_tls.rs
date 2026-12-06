//! Worker-side TLS on the original client TCP connection. No TLS private
//! keys or application data pass through the master. Bounded pending handshakes.
use crate::handoff::{HandoffListener,HandoffPeer,valid_host};
use axum::{extract::connect_info::Connected,serve::{IncomingStream,Listener}};
use futures_util::stream::{FuturesUnordered,StreamExt};
use std::{future::Future,io,net::SocketAddr,pin::Pin,sync::Arc,time::Duration};
use tokio::{net::TcpStream,time::timeout};
use tokio_rustls::{server::TlsStream,TlsAcceptor};
type Pending=Pin<Box<dyn Future<Output=Option<(TlsStream<TcpStream>,SocketAddr)>>+Send>>;
pub struct TlsHandoffListener{
    inner:HandoffListener,
    acceptor:TlsAcceptor,
    hosts:Arc<Vec<String>>,
    pending:FuturesUnordered<Pending>,
}
impl TlsHandoffListener{
    pub fn new(inner:HandoffListener,config:Arc<rustls::ServerConfig>,hosts:Vec<String>)->Self{
        Self{inner,acceptor:TlsAcceptor::from(config),hosts:Arc::new(hosts),pending:FuturesUnordered::new()}
    }
}
impl Connected<IncomingStream<'_,TlsHandoffListener>> for HandoffPeer{
    fn connect_info(stream:IncomingStream<'_,TlsHandoffListener>)->Self{Self(*stream.remote_addr())}
}
impl Listener for TlsHandoffListener{
    type Io=TlsStream<TcpStream>;type Addr=SocketAddr;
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
