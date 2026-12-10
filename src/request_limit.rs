//! Active HTTP requests/streams, independent of TCP admission.
use axum::body::{Body,Bytes};
use http_body::{Body as HttpBody,Frame,SizeHint};
use std::{pin::Pin,sync::Arc,task::{Context,Poll}};
use crate::connection_limit::Lease;
#[derive(Clone)]
pub(crate) struct RequestLease(pub Arc<Lease>);
struct HeldBody{inner:Body,lease:Option<Arc<Lease>>}
impl HttpBody for HeldBody{
    type Data=Bytes;type Error=axum::Error;
    fn poll_frame(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<Option<Result<Frame<Bytes>,Self::Error>>>{
        let this=self.get_mut();
        let result=Pin::new(&mut this.inner).poll_frame(cx);
        if matches!(&result,Poll::Ready(None)|Poll::Ready(Some(Err(_)))){this.lease.take();}
        result
    }
    fn is_end_stream(&self)->bool{self.inner.is_end_stream()}
    fn size_hint(&self)->SizeHint{self.inner.size_hint()}
}
pub(crate) fn hold(body:Body,lease:Arc<Lease>)->Body{
    if body.is_end_stream(){return body}
    Body::new(HeldBody{inner:body,lease:Some(lease)})
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn lease_follows_body(){
        let cfg:crate::connection_limit::Config=toml::from_str("max_total=1\nmax_per_ip=1").unwrap();
        let limit=cfg.compile().unwrap();
        let peer="127.0.0.1:0".parse().unwrap();
        let lease=limit.acquire(peer).unwrap();
        let body=hold(Body::from("data"),Arc::new(lease));
        assert!(limit.acquire(peer).is_none());
        drop(body);
        assert!(limit.acquire(peer).is_some());
    }
}
