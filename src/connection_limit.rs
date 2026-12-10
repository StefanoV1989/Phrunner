//! TCP socket admission; lease follows the actual socket through handshake and HTTP.
use axum::{extract::connect_info::Connected,serve::{IncomingStream,Listener}};
use serde::Deserialize;
use std::{collections::HashMap,hash::{BuildHasher,RandomState},io,net::{IpAddr,SocketAddr},pin::Pin,sync::{Arc,Mutex},task::{Context,Poll},time::Duration};
use tokio::{io::{AsyncRead,AsyncWrite,ReadBuf},net::{TcpListener,TcpStream},sync::{OwnedSemaphorePermit,Semaphore}};
use tokio_rustls::{server::TlsStream,TlsAcceptor};
use futures_util::{stream::FuturesUnordered,StreamExt};
use std::future::Future;
const SHARDS:usize=64;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config{max_total:usize,#[serde(default)]max_per_ip:usize}
pub struct Limit{global:Arc<Semaphore>,per_ip:usize,hash:RandomState,shards:Vec<Mutex<HashMap<IpAddr,usize>>>}
impl Config{
    pub fn compile(self)->Result<Arc<Limit>,&'static str>{
        if !(1..=65536).contains(&self.max_total)||self.max_per_ip>self.max_total{return Err("invalid access.connections limits")}
        Ok(Arc::new(Limit{global:Arc::new(Semaphore::new(self.max_total)),per_ip:self.max_per_ip,
            hash:RandomState::new(),shards:if self.max_per_ip==0{Vec::new()}else{(0..SHARDS).map(|_|Mutex::new(HashMap::new())).collect()}}))
    }
}
pub(crate) struct Lease{_global:OwnedSemaphorePermit,ip:Option<(Arc<Limit>,usize,IpAddr)>}
impl Drop for Lease{
    fn drop(&mut self){
        if let Some((limit,index,ip))=&self.ip{
            let mut map=limit.shards[*index].lock().unwrap_or_else(|p|p.into_inner());
            if let Some(n)=map.get_mut(ip){*n-=1;if *n==0{map.remove(ip);}}
        }
    }
}
impl Limit{
    pub(crate) fn acquire(self:&Arc<Self>,peer:SocketAddr)->Option<Lease>{
        let global=self.global.clone().try_acquire_owned().ok()?;
        if self.per_ip==0{return Some(Lease{_global:global,ip:None})}
        let ip=match peer.ip(){IpAddr::V6(v)=>v.to_ipv4_mapped().map(IpAddr::V4).unwrap_or(IpAddr::V6(v)),ip=>ip};
        let index=(self.hash.hash_one(ip) as usize)%SHARDS;
        let mut map=self.shards[index].try_lock().ok()?;
        let n=map.entry(ip).or_insert(0);
        if *n>=self.per_ip{return None}
        *n+=1;drop(map);
        Some(Lease{_global:global,ip:Some((self.clone(),index,ip))})
    }
}
pub struct LimitedIo<T>{inner:T,_lease:Option<Lease>}
impl<T> LimitedIo<T>{pub fn inner(&self)->&T{&self.inner}}
impl<T:AsyncRead+Unpin> AsyncRead for LimitedIo<T>{
    fn poll_read(self:Pin<&mut Self>,cx:&mut Context<'_>,buf:&mut ReadBuf<'_>)->Poll<io::Result<()>>{Pin::new(&mut self.get_mut().inner).poll_read(cx,buf)}
}
impl<T:AsyncWrite+Unpin> AsyncWrite for LimitedIo<T>{
    fn poll_write(self:Pin<&mut Self>,cx:&mut Context<'_>,buf:&[u8])->Poll<io::Result<usize>>{Pin::new(&mut self.get_mut().inner).poll_write(cx,buf)}
    fn poll_flush(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<io::Result<()>>{Pin::new(&mut self.get_mut().inner).poll_flush(cx)}
    fn poll_shutdown(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<io::Result<()>>{Pin::new(&mut self.get_mut().inner).poll_shutdown(cx)}
    fn is_write_vectored(&self)->bool{self.inner.is_write_vectored()}
    fn poll_write_vectored(self:Pin<&mut Self>,cx:&mut Context<'_>,bufs:&[io::IoSlice<'_>])->Poll<io::Result<usize>>{Pin::new(&mut self.get_mut().inner).poll_write_vectored(cx,bufs)}
}
pub struct LimitedListener<L>{inner:L,limit:Option<Arc<Limit>>}
impl<L> LimitedListener<L>{pub fn new(inner:L,limit:Option<Arc<Limit>>)->Self{Self{inner,limit}}}
impl<L:Listener<Addr=SocketAddr>> Listener for LimitedListener<L>{
    type Io=LimitedIo<L::Io>;type Addr=SocketAddr;
    async fn accept(&mut self)->(Self::Io,Self::Addr){
        loop{
            let (inner,peer)=self.inner.accept().await;
            let lease=match &self.limit{Some(l)=>match l.acquire(peer){Some(p)=>Some(p),None=>{drop(inner);tokio::task::yield_now().await;continue}},None=>None};
            return (LimitedIo{inner,_lease:lease},peer)
        }
    }
    fn local_addr(&self)->io::Result<Self::Addr>{self.inner.local_addr()}
}
#[derive(Clone,Copy)]
pub struct DirectPeer(pub SocketAddr);
impl<L:Listener<Addr=SocketAddr>> Connected<IncomingStream<'_,LimitedListener<L>>> for DirectPeer{
    fn connect_info(stream:IncomingStream<'_,LimitedListener<L>>)->Self{Self(*stream.remote_addr())}
}
impl Connected<IncomingStream<'_,LimitedListener<crate::handoff::HandoffListener>>> for crate::handoff::HandoffPeer{
    fn connect_info(stream:IncomingStream<'_,LimitedListener<crate::handoff::HandoffListener>>)->Self{Self(*stream.remote_addr())}
}
type Pending=Pin<Box<dyn Future<Output=Option<(TlsStream<LimitedIo<TcpStream>>,SocketAddr)>>+Send>>;
pub struct DirectTlsListener{inner:LimitedListener<TcpListener>,acceptor:TlsAcceptor,pending:FuturesUnordered<Pending>}
impl DirectTlsListener{
    pub fn new(listener:TcpListener,limit:Option<Arc<Limit>>,config:Arc<rustls::ServerConfig>)->Self{
        Self{inner:LimitedListener::new(listener,limit),acceptor:TlsAcceptor::from(config),pending:FuturesUnordered::new()}
    }
}
impl Connected<IncomingStream<'_,DirectTlsListener>> for DirectPeer{
    fn connect_info(stream:IncomingStream<'_,DirectTlsListener>)->Self{Self(*stream.remote_addr())}
}
impl Listener for DirectTlsListener{
    type Io=TlsStream<LimitedIo<TcpStream>>;type Addr=SocketAddr;
    async fn accept(&mut self)->(Self::Io,Self::Addr){
        loop{
            tokio::select!{
                result=self.pending.next(),if !self.pending.is_empty()=>{if let Some(Some(pair))=result{return pair}}
                (stream,peer)=self.inner.accept(),if self.pending.len()<128=>{
                    let _=stream.inner().set_nodelay(true);
                    let acceptor=self.acceptor.clone();
                    self.pending.push(Box::pin(async move{
                        let tls=tokio::time::timeout(Duration::from_secs(5),acceptor.accept(stream)).await.ok()?.ok()?;
                        Some((tls,peer))
                    }));
                }
            }
        }
    }
    fn local_addr(&self)->io::Result<Self::Addr>{self.inner.local_addr()}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn leases(){
        let l=Config{max_total:2,max_per_ip:1}.compile().unwrap();
        let a="192.0.2.1:1".parse().unwrap();let b="192.0.2.2:1".parse().unwrap();let c="192.0.2.3:1".parse().unwrap();
        let x=l.acquire(a).unwrap();
        assert!(l.acquire("[::ffff:192.0.2.1]:2".parse().unwrap()).is_none());
        let y=l.acquire(b).unwrap();assert!(l.acquire(c).is_none());
        drop(x);assert!(l.acquire(c).is_some());drop(y);
        assert!(l.acquire(a).is_some());
    }
}
