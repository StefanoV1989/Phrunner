//! Per-response pacing. Demand-driven, no producer queue or extra data copy.
use axum::body::{Body,Bytes};
use http_body::{Body as HttpBody,Frame,SizeHint};
use serde::Deserialize;
use std::{future::Future,pin::Pin,task::{Context,Poll},time::Duration};
use tokio::time::{Instant,Sleep};
const CHUNK:usize=16*1024;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config{bytes_per_second:u64}
impl Config{
    pub fn compile(self)->Result<u64,&'static str>{
        if !(1024..=1_073_741_824).contains(&self.bytes_per_second){return Err("bandwidth.bytes_per_second must be 1024..1073741824")}
        Ok(self.bytes_per_second)
    }
}
struct Paced{
    inner:Body,rate:u64,pending:Bytes,next:Option<Pin<Box<Sleep>>>,exact:Option<u64>,
}
impl HttpBody for Paced{
    type Data=Bytes;type Error=axum::Error;
    fn poll_frame(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<Option<Result<Frame<Bytes>,Self::Error>>>{
        let this=self.get_mut();
        if let Some(timer)=&mut this.next{
            if timer.as_mut().poll(cx).is_pending(){return Poll::Pending}
            this.next=None;
        }
        if this.pending.is_empty(){
            match Pin::new(&mut this.inner).poll_frame(cx){
                Poll::Ready(Some(Ok(frame)))=>match frame.into_data(){
                    Ok(data)=>{if data.is_empty(){return Poll::Ready(Some(Ok(Frame::data(data))))}this.pending=data;},
                    Err(frame)=>return Poll::Ready(Some(Ok(frame))),
                },
                other=>return other,
            }
        }
        // A low rate never gets an initial 16KiB burst; at most one
        // tenth-second quantum, bounded to 16KiB (minimum one byte).
        let chunk=CHUNK.min((this.rate/10).max(1) as usize).min(this.pending.len());
        let data=this.pending.split_to(chunk);
        if let Some(n)=&mut this.exact{*n=n.saturating_sub(chunk as u64)}
        // Schedule the next quantum from the current poll, not from an
        // old deadline. Slow clients do not accumulate unlimited credit.
        let duration=Duration::from_secs_f64(chunk as f64/this.rate as f64);
        this.next=Some(Box::pin(tokio::time::sleep_until(Instant::now()+duration)));
        Poll::Ready(Some(Ok(Frame::data(data))))
    }
    fn is_end_stream(&self)->bool{self.pending.is_empty()&&self.inner.is_end_stream()}
    fn size_hint(&self)->SizeHint{let mut h=SizeHint::new();if let Some(n)=self.exact{h.set_exact(n)}h}
}
pub fn wrap(body:Body,rate:u64)->Body{
    if body.is_end_stream(){return body}
    let exact=body.size_hint().exact();
    Body::new(Paced{inner:body,rate,pending:Bytes::new(),next:None,exact})
}
#[cfg(test)]
mod tests{
    use super::*;
    #[tokio::test]
    async fn pacing(){
        let body=wrap(Body::from(vec![b'x';1024]),2048);
        let start=Instant::now();
        let bytes=axum::body::to_bytes(body,2048).await.unwrap();
        assert_eq!(bytes.len(),1024);
        assert!(start.elapsed()>=Duration::from_millis(390));
    }
}
