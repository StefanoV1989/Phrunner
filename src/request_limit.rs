//! Active HTTP requests/streams, independent of TCP admission.
use axum::body::{Body,Bytes};
use http_body::{Body as HttpBody,Frame,SizeHint};
use std::{pin::Pin,task::{Context,Poll}};
use crate::connection_limit::Lease;
struct HeldBody{inner:Body,lease:Option<Lease>}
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
pub fn hold(body:Body,lease:Lease)->Body{
    if body.is_end_stream(){return body}
    Body::new(HeldBody{inner:body,lease:Some(lease)})
}
