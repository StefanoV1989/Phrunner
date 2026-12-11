//! Bounded ghost-download state, used locally or in the site master broker.
//! Trusted adapters supply credentials and confined descriptors.
use base64::{engine::general_purpose::URL_SAFE_NO_PAD,Engine};
use sha2::{Digest,Sha256};
use subtle::ConstantTimeEq;
use std::{collections::HashMap,net::IpAddr,sync::{Arc,Mutex},time::{Duration,Instant}};

type Key=[u8;32];
const MAX_TTL:Duration=Duration::from_secs(86400);
const MAX_CREDENTIAL:usize=8192;
const MAX_RANGES:usize=128;
const EXTRA_ATTEMPTS:u16=128;
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum Error{Invalid,Unavailable,Busy,Capacity,Entropy}
#[derive(Clone)]
pub struct Binding{credential:Option<Key>,ip:Option<IpAddr>}
impl Binding{
    // Credential is supplied by a trusted application adapter, not a client user ID.
    pub fn new(credential:Option<&[u8]>,ip:Option<IpAddr>)->Result<Self,Error>{
        let credential=credential.map(|c|{
            if c.is_empty()||c.len()>MAX_CREDENTIAL{return Err(Error::Invalid)}
            let mut h=Sha256::new();h.update(b"server-download-credential-v1\0");h.update(c);
            Ok(<Key>::from(h.finalize()))
        }).transpose()?;
        Ok(Self{credential,ip})
    }
    fn matches(&self,other:&Self)->bool{
        let cred=match (&self.credential,&other.credential){
            (None,_)=>true,(Some(a),Some(b))=>bool::from(a.ct_eq(b)),_=>false
        };
        cred&&self.ip.map_or(true,|ip|other.ip==Some(ip))
    }
}
#[derive(Clone)]
pub struct Options{pub ttl:Duration,pub max_downloads:u16,pub resume:bool,pub binding:Binding}
struct Entry<T>{
    value:Arc<T>,len:u64,deadline:Instant,remaining:u16,resume:bool,binding:Binding,
    active:bool,attempts_left:u16,ranges:Vec<(u64,u64)>
}
pub struct Registry<T>{entries:Mutex<HashMap<Key,Entry<T>>>,capacity:usize}
fn digest(bytes:&[u8])->Key{
    let mut h=Sha256::new();h.update(b"server-download-token-v1\0");h.update(bytes);h.finalize().into()
}
fn token_key(token:&str)->Result<Key,Error>{
    if token.len()!=43{return Err(Error::Unavailable)}
    let bytes=URL_SAFE_NO_PAD.decode(token).map_err(|_|Error::Unavailable)?;
    if bytes.len()!=32||URL_SAFE_NO_PAD.encode(&bytes)!=token{return Err(Error::Unavailable)}
    Ok(digest(&bytes))
}
impl<T> Registry<T>{
    pub fn new(capacity:usize)->Result<Arc<Self>,Error>{
        if !(1..=16384).contains(&capacity){return Err(Error::Invalid)}
        Ok(Arc::new(Self{entries:Mutex::new(HashMap::new()),capacity}))
    }
    pub fn issue(&self,value:T,len:u64,options:Options,now:Instant)->Result<String,Error>{
        if options.ttl.is_zero()||options.ttl>MAX_TTL||!(1..=100).contains(&options.max_downloads)
            || (options.resume&&options.max_downloads!=1){return Err(Error::Invalid)}
        let deadline=now.checked_add(options.ttl).ok_or(Error::Invalid)?;
        let mut entries=self.entries.lock().map_err(|_|Error::Unavailable)?;
        entries.retain(|_,e|now<e.deadline);
        if entries.len()>=self.capacity{return Err(Error::Capacity)}
        for _ in 0..4{
            let mut raw=[0u8;32];getrandom::getrandom(&mut raw).map_err(|_|Error::Entropy)?;
            let key=digest(&raw);
            if entries.contains_key(&key){continue}
            entries.insert(key,Entry{value:Arc::new(value),len,deadline,remaining:options.max_downloads,
                resume:options.resume,binding:options.binding,active:false,attempts_left:options.max_downloads+EXTRA_ATTEMPTS,ranges:Vec::new()});
            return Ok(URL_SAFE_NO_PAD.encode(raw))
        }
        Err(Error::Entropy)
    }
    // Caller must already have checked site and method. HEAD uses inspect, not acquire.
    pub fn inspect(&self,token:&str,binding:&Binding,now:Instant)->Result<(Arc<T>,u64),Error>{
        let key=token_key(token)?;
        let entries=self.entries.lock().map_err(|_|Error::Unavailable)?;
        let e=entries.get(&key).filter(|e|now<e.deadline&&e.binding.matches(binding)).ok_or(Error::Unavailable)?;
        Ok((e.value.clone(),e.len))
    }
    pub fn acquire(self:&Arc<Self>,token:&str,binding:&Binding,start:u64,end:u64,now:Instant)->Result<Lease<T>,Error>{
        let key=token_key(token)?;
        let mut entries=self.entries.lock().map_err(|_|Error::Unavailable)?;
        let e=entries.get_mut(&key).filter(|e|now<e.deadline&&e.binding.matches(binding)).ok_or(Error::Unavailable)?;
        if e.active{return Err(Error::Busy)}
        if start>end||end>e.len||(start==end&&e.len!=0)||(!e.resume&&(start!=0||end!=e.len)){return Err(Error::Invalid)}
        if e.attempts_left==0{entries.remove(&key);return Err(Error::Unavailable)}
        e.attempts_left-=1;
        e.active=true;
        Ok(Lease{registry:self.clone(),key,value:e.value.clone(),start,end,finished:false})
    }
    // Trusted issuer only. Streaming adapters check live() before emission.
    pub fn revoke(&self,token:&str)->bool{
        token_key(token).ok().and_then(|key|self.entries.lock().ok().and_then(|mut e|e.remove(&key))).is_some()
    }
    pub fn cleanup(&self,now:Instant)->usize{
        let Ok(mut entries)=self.entries.lock()else{return 0};
        let before=entries.len();entries.retain(|_,e|now<e.deadline);before-entries.len()
    }
}
pub struct Lease<T>{registry:Arc<Registry<T>>,key:Key,pub value:Arc<T>,start:u64,end:u64,finished:bool}
impl<T> Lease<T>{
    pub fn live(&self,now:Instant)->bool{
        self.registry.entries.lock().ok().is_some_and(|e|e.get(&self.key).is_some_and(|e|e.active&&now<e.deadline))
    }
    // Only bytes actually emitted by the trusted body adapter may be reported.
    // This measures server-side emission, not persistence on the receiving device.
    pub fn finish(mut self,emitted:u64,now:Instant)->Result<bool,Error>{
        let mut entries=self.registry.entries.lock().map_err(|_|Error::Unavailable)?;
        let Some(e)=entries.get_mut(&self.key)else{self.finished=true;return Err(Error::Unavailable)};
        if now>=e.deadline{entries.remove(&self.key);self.finished=true;return Err(Error::Unavailable)}
        if emitted>self.end-self.start{entries.remove(&self.key);self.finished=true;return Err(Error::Invalid)}
        e.active=false;
        let complete=if e.resume{
            if emitted>0{
                e.ranges.push((self.start,self.start+emitted));
                e.ranges.sort_unstable();
                let mut merged:Vec<(u64,u64)>=Vec::with_capacity(e.ranges.len());
                for (a,b) in e.ranges.drain(..){
                    if let Some(last)=merged.last_mut(){if a<=last.1{last.1=last.1.max(b);continue}}
                    merged.push((a,b));
                }
                if merged.len()>MAX_RANGES{entries.remove(&self.key);self.finished=true;return Err(Error::Capacity)}
                e.ranges=merged;
            }
            e.len==0||e.ranges.first()==Some(&(0,e.len))
        }else{emitted==e.len};
        if complete{e.remaining-=1;e.ranges.clear();}
        let consumed=e.remaining==0;
        if consumed{entries.remove(&self.key);}
        self.finished=true;
        Ok(consumed)
    }
}
impl<T> Drop for Lease<T>{
    fn drop(&mut self){
        if !self.finished{if let Ok(mut entries)=self.registry.entries.lock(){if let Some(e)=entries.get_mut(&self.key){e.active=false;}}}
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    fn bind(c:&str)->Binding{Binding::new(Some(c.as_bytes()),None).unwrap()}
    fn opts(resume:bool,count:u16)->Options{Options{ttl:Duration::from_secs(30),max_downloads:count,resume,binding:bind("session-a")}}
    #[test]fn opaque_scope_expiry_revocation(){
        let now=Instant::now();let a=Registry::new(2).unwrap();let b=Registry::<&str>::new(2).unwrap();
        let token=a.issue("file",100,opts(false,1),now).unwrap();
        assert_eq!(token.len(),43);assert!(a.inspect(&token,&bind("session-b"),now).is_err());
        assert!(b.inspect(&token,&bind("session-a"),now).is_err());
        assert!(a.inspect(&token,&bind("session-a"),now+Duration::from_secs(30)).is_err());
        assert_eq!(a.cleanup(now+Duration::from_secs(30)),1);
        let token=a.issue("file",100,opts(false,1),now).unwrap();
        assert!(a.revoke(&token));assert!(!a.revoke(&token));
        assert!(a.inspect(&token,&bind("session-a"),now).is_err());
    }
    #[test]fn exclusive_lease_and_limited_use(){
        let now=Instant::now();let r=Registry::new(1).unwrap();let b=bind("session-a");
        let t=r.issue("file",10,opts(false,2),now).unwrap();
        assert_eq!(r.issue("other",10,opts(false,1),now),Err(Error::Capacity));
        let l=r.acquire(&t,&b,0,10,now).unwrap();
        assert!(matches!(r.acquire(&t,&b,0,10,now),Err(Error::Busy)));
        drop(l);assert!(!r.acquire(&t,&b,0,10,now).unwrap().finish(5,now).unwrap());
        assert!(!r.acquire(&t,&b,0,10,now).unwrap().finish(10,now).unwrap());
        assert!(r.acquire(&t,&b,0,10,now).unwrap().finish(10,now).unwrap());
        assert!(r.inspect(&t,&b,now).is_err());
    }
    #[test]fn overlapping_and_out_of_order_ranges(){
        let now=Instant::now();let r=Registry::new(1).unwrap();let b=bind("session-a");
        let t=r.issue((),100,opts(true,1),now).unwrap();
        for (a,z,n) in [(50,100,50),(20,70,50),(0,40,19)]{
            assert!(!r.acquire(&t,&b,a,z,now).unwrap().finish(n,now).unwrap());
        }
        assert!(r.acquire(&t,&b,19,20,now).unwrap().finish(1,now).unwrap());
        assert!(r.inspect(&t,&b,now).is_err());
    }
    #[test]fn concurrent_attempts_and_live_revocation(){
        let now=Instant::now();let r=Registry::new(4).unwrap();let b=bind("session-a");
        let t=r.issue((),10,opts(false,1),now).unwrap();
        let barrier=Arc::new(std::sync::Barrier::new(8));
        let mut threads=Vec::new();
        for _ in 0..8{
            let (r,b,t,barrier)=(r.clone(),b.clone(),t.clone(),barrier.clone());
            threads.push(std::thread::spawn(move||{
                barrier.wait();let lease=r.acquire(&t,&b,0,10,now).ok();barrier.wait();lease.is_some()
            }));
        }
        assert_eq!(threads.into_iter().map(|t|usize::from(t.join().unwrap())).sum::<usize>(),1);
        let lease=r.acquire(&t,&b,0,10,now).unwrap();
        assert!(lease.live(now));assert!(r.revoke(&t));assert!(!lease.live(now));
        assert_eq!(lease.finish(10,now),Err(Error::Unavailable));
    }
    #[test]fn retry_budget_is_bounded_and_invalid_finish_revokes(){
        let now=Instant::now();let r=Registry::new(2).unwrap();let b=bind("session-a");
        let t=r.issue((),10,opts(false,1),now).unwrap();
        for _ in 0..129{assert!(!r.acquire(&t,&b,0,10,now).unwrap().finish(1,now).unwrap());}
        assert!(matches!(r.acquire(&t,&b,0,10,now),Err(Error::Unavailable)));
        assert!(r.inspect(&t,&b,now).is_err());
        let t=r.issue((),10,opts(false,1),now).unwrap();
        assert_eq!(r.acquire(&t,&b,0,10,now).unwrap().finish(11,now),Err(Error::Invalid));
        assert!(r.inspect(&t,&b,now).is_err());
    }
    #[test]fn optional_ip_and_empty_file(){
        let now=Instant::now();let r=Registry::new(1).unwrap();let mut o=opts(true,1);
        o.binding=Binding::new(Some(b"session-a"),Some("127.0.0.1".parse().unwrap())).unwrap();
        let t=r.issue((),0,o,now).unwrap();
        assert!(r.inspect(&t,&bind("session-a"),now).is_err());
        let b=Binding::new(Some(b"session-a"),Some("127.0.0.1".parse().unwrap())).unwrap();
        assert!(r.acquire(&t,&b,0,0,now).unwrap().finish(0,now).unwrap());
    }
}
