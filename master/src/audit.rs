//! Optional structured master lifecycle/management events. No tenant input or raw diagnostics.
use serde::Serialize;
use std::{io::Write,sync::{Arc,mpsc::{self,SyncSender},atomic::{AtomicU64,Ordering::Relaxed}},thread,time::{SystemTime,UNIX_EPOCH}};
#[derive(Serialize)]
struct Event{ts_unix_ms:u64,kind:&'static str,event:&'static str,site:Option<String>,pid:Option<u32>,generation:Option<u64>,success:Option<bool>,#[serde(skip_serializing_if="Option::is_none")] status:Option<u16>,#[serde(skip_serializing_if="Option::is_none")] peer_ip:Option<std::net::IpAddr>,#[serde(skip_serializing_if="Option::is_none")] duration_us:Option<u64>}
fn event(kind:&'static str,code:&'static str,site:Option<&str>,pid:Option<u32>,generation:Option<u64>,success:Option<bool>)->Event{
    Event{ts_unix_ms:SystemTime::now().duration_since(UNIX_EPOCH).map_or(0,|d|d.as_millis().min(u64::MAX as u128) as u64),
        kind,event:code,site:site.map(str::to_owned),pid,generation,success,status:None,peer_ip:None,duration_us:None}
}
fn write(event:&Event)->std::io::Result<()>{
    let line=serde_json::to_string(event).map_err(std::io::Error::other)?;
    writeln!(std::io::stderr().lock(),"SAKER_AUDIT {line}")
}
#[derive(Clone)]
pub struct Sink{tx:SyncSender<Event>,dropped:Arc<AtomicU64>}
impl Sink{
    fn enqueue(&self,e:Event){if self.tx.try_send(e).is_err(){self.dropped.fetch_add(1,Relaxed);}}
    pub fn ingress(&self,code:&'static str,site:&str,status:u16,peer:Option<std::net::IpAddr>,elapsed:std::time::Duration,success:bool){
        let mut e=event("http_policy",code,Some(site),None,None,Some(success));
        e.status=Some(status);e.peer_ip=peer;e.duration_us=Some(elapsed.as_micros().min(u64::MAX as u128) as u64);self.enqueue(e);
    }
    pub fn emit(&self,code:&'static str,site:Option<&str>,pid:Option<u32>,generation:Option<u64>,success:Option<bool>){
        self.enqueue(event("supervisor",code,site,pid,generation,success));
    }
}
pub struct Audit{sink:Option<Sink>,writer:Option<thread::JoinHandle<()>>}
impl Audit{
    pub fn start(enabled:bool)->std::io::Result<Self>{
        if !enabled{return Ok(Self{sink:None,writer:None})}
        let (tx,rx)=mpsc::sync_channel::<Event>(1024);
        let dropped=Arc::new(AtomicU64::new(0));let count=dropped.clone();
        let writer=thread::Builder::new().name("saker-master-audit".into()).spawn(move||{
            for e in rx{if write(&e).is_err(){count.fetch_add(1,Relaxed);}}
            let n=count.load(Relaxed);
            if n!=0{let _=writeln!(std::io::stderr().lock(),"SAKER_AUDIT_DROPPED {n}");}
        })?;
        Ok(Self{sink:Some(Sink{tx,dropped}),writer:Some(writer)})
    }
    pub fn sink(&self)->Option<Sink>{self.sink.clone()}
}
impl Drop for Audit{fn drop(&mut self){self.sink.take();if let Some(writer)=self.writer.take(){let _=writer.join();}}}
pub fn management(code:&'static str,success:bool){
    let _=write(&event("management",code,None,Some(std::process::id()),None,Some(success)));
}
