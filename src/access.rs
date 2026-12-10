//! Optional site access policy. Never use an untrusted forwarded address.
use axum::http::{header,HeaderMap,StatusCode};
use serde::Deserialize;
use std::{collections::HashMap,hash::{BuildHasher,RandomState},net::IpAddr,sync::{Mutex,TryLockError},time::{Duration,Instant}};
const SHARDS:usize=64;
const MAX_CHAIN:usize=32;
fn canonical(ip:IpAddr)->IpAddr{
    match ip{IpAddr::V6(v)=>v.to_ipv4_mapped().map(IpAddr::V4).unwrap_or(ip),_=>ip}
}
#[derive(Clone,Copy,Debug)]
struct Cidr{network:u128,bits:u8,v4:bool}
fn number(ip:IpAddr)->(u128,u8,bool){
    match canonical(ip){IpAddr::V4(v)=>(u32::from(v) as u128,32,true),IpAddr::V6(v)=>(u128::from(v),128,false)}
}
impl Cidr{
    fn parse(s:&str)->Result<Self,&'static str>{
        let (addr,prefix)=s.split_once('/').map_or((s,None),|(a,p)|(a,Some(p)));
        let ip:IpAddr=addr.parse().map_err(|_|"invalid access CIDR address")?;
        // IPv4-mapped textual addresses are accepted as host addresses only;
        // require ordinary IPv4 CIDR notation for ranges.
        if prefix.is_some()&&canonical(ip)!=ip{return Err("use IPv4 CIDR notation for mapped ranges")}
        let (value,width,v4)=number(ip);
        let bits=match prefix{Some(p)=>p.parse::<u8>().map_err(|_|"invalid access CIDR prefix")?,None=>width};
        if bits>width{return Err("invalid access CIDR prefix")}
        let shift=width-bits;
        let network=if bits==0{0}else{(value>>shift)<<shift};
        if network!=value{return Err("access CIDR must use the network address")}
        Ok(Self{network,bits,v4})
    }
    fn matches(self,ip:IpAddr)->bool{
        let (v,width,v4)=number(ip);
        v4==self.v4&&(self.bits==0||(v>>(width-self.bits))==(self.network>>(width-self.bits)))
    }
}
fn compile_cidrs(values:Vec<String>)->Result<Vec<Cidr>,&'static str>{
    if values.len()>256{return Err("at most 256 access CIDRs per list")}
    values.iter().map(|v|Cidr::parse(v)).collect()
}
fn contains(list:&[Cidr],ip:IpAddr)->bool{list.iter().any(|c|c.matches(ip))}
#[derive(Clone,Copy,Default,Deserialize,PartialEq,Eq)]
#[serde(rename_all="snake_case")]
enum Forwarded{#[default] Off,XForwardedFor,Cloudflare}
#[derive(Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub struct Config{
    allow:Vec<String>,deny:Vec<String>,trusted_proxies:Vec<String>,
    forwarded:Forwarded,
    rate:Option<RateConfig>,
    pub connections:Option<crate::connection_limit::Config>,
    pub requests:Option<crate::connection_limit::Config>,
    pub basic_auth:Option<crate::basic_auth::Config>,
    forwarded_scheme:bool,
    pub hotlink:Option<crate::hotlink::Config>,
    pub bandwidth:Option<crate::bandwidth::Config>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RateConfig{requests_per_second:u32,burst:u32,#[serde(default="default_clients")] max_clients:usize}
fn default_clients()->usize{16384}
pub struct Policy{
    allow:Vec<Cidr>,deny:Vec<Cidr>,trusted:Vec<Cidr>,forwarded:Forwarded,rate:Option<Limiter>,forwarded_scheme:bool,
}
impl Config{
    pub fn compile(self)->Result<Option<Policy>,&'static str>{
        let allow=compile_cidrs(self.allow)?;let deny=compile_cidrs(self.deny)?;let trusted=compile_cidrs(self.trusted_proxies)?;
        if (self.forwarded==Forwarded::Off)!=trusted.is_empty(){return Err("access.forwarded and trusted_proxies must be configured together")}
        if trusted.iter().any(|c|c.bits==0){return Err("access.trusted_proxies cannot trust every address")}
        if self.forwarded_scheme&&self.forwarded==Forwarded::Off{return Err("forwarded_scheme requires trusted proxy identity")}
        let rate=self.rate.map(Limiter::new).transpose()?;
        if allow.is_empty()&&deny.is_empty()&&rate.is_none()&&trusted.is_empty(){return Ok(None)}
        Ok(Some(Policy{allow,deny,trusted,forwarded:self.forwarded,rate,forwarded_scheme:self.forwarded_scheme}))
    }
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum Rejection{InvalidForwarding,Forbidden,RateLimited,Overloaded}
impl Rejection{
    pub fn status(self)->StatusCode{
        match self{Self::InvalidForwarding=>StatusCode::BAD_REQUEST,Self::Forbidden=>StatusCode::FORBIDDEN,Self::RateLimited=>StatusCode::TOO_MANY_REQUESTS,Self::Overloaded=>StatusCode::SERVICE_UNAVAILABLE}
    }
    pub fn message(self)->&'static str{
        match self{Self::InvalidForwarding=>"Invalid forwarded identity",Self::Forbidden=>"Forbidden",Self::RateLimited=>"Too many requests",Self::Overloaded=>"Access policy capacity reached"}
    }
}
#[derive(Clone,Copy,Debug)]
pub struct Identity{pub ip:IpAddr,pub forwarded:bool}
fn nominated(headers:&HeaderMap,name:&str)->bool{
    headers.get_all(header::CONNECTION).iter().any(|v|v.to_str().map_or(true,|s|s.split(',').any(|n|n.trim().eq_ignore_ascii_case(name))))
}
impl Policy{
    pub fn evaluate(&self,peer:IpAddr,headers:&HeaderMap)->Result<Identity,Rejection>{
        self.evaluate_observed(peer,headers,|_|{})
    }
    pub fn evaluate_observed(&self,peer:IpAddr,headers:&HeaderMap,observed:impl FnOnce(Identity))->Result<Identity,Rejection>{
        let identity=self.identity(peer,headers)?;
        observed(identity);
        if contains(&self.deny,identity.ip)||(!self.allow.is_empty()&&!contains(&self.allow,identity.ip)){return Err(Rejection::Forbidden)}
        if let Some(rate)=&self.rate{rate.check(identity.ip,Instant::now())?}
        Ok(identity)
    }
    pub fn scheme(&self,identity:Identity,tls:bool,headers:&HeaderMap)->Result<bool,Rejection>{
        if !self.forwarded_scheme||!identity.forwarded{return Ok(tls)}
        let name="x-forwarded-proto";
        if nominated(headers,name){return Err(Rejection::InvalidForwarding)}
        let mut values=headers.get_all(name).iter();
        let value=values.next().ok_or(Rejection::InvalidForwarding)?;
        if values.next().is_some(){return Err(Rejection::InvalidForwarding)}
        match value.as_bytes(){b"https"=>Ok(true),b"http"=>Ok(false),_=>Err(Rejection::InvalidForwarding)}
    }
    fn identity(&self,peer:IpAddr,headers:&HeaderMap)->Result<Identity,Rejection>{
        let peer=canonical(peer);
        if self.forwarded==Forwarded::Off||!contains(&self.trusted,peer){
            return Ok(Identity{ip:peer,forwarded:false})
        }
        let invalid=Rejection::InvalidForwarding;
        let name=match self.forwarded{Forwarded::XForwardedFor=>"x-forwarded-for",Forwarded::Cloudflare=>"cf-connecting-ip",Forwarded::Off=>unreachable!()};
        if nominated(headers,name){return Err(invalid)}
        let mut values=headers.get_all(name).iter();
        let value=values.next().ok_or(invalid)?;
        // Trusted edge must consolidate to one header. No ports, brackets,
        // zone ids, unknown tokens or ambiguous duplicate field lines.
        if values.next().is_some()||value.as_bytes().len()>2048{return Err(invalid)}
        let value=value.to_str().map_err(|_|invalid)?;
        if self.forwarded==Forwarded::Cloudflare{
            let ip=canonical(value.trim().parse().map_err(|_|invalid)?);
            return Ok(Identity{ip,forwarded:true})
        }
        let mut chain=Vec::new();
        for part in value.split(','){
            if chain.len()>=MAX_CHAIN{return Err(invalid)}
            chain.push(canonical(part.trim().parse().map_err(|_|invalid)?));
        }
        // Ignore claims to the left of the first untrusted hop. An all-trusted
        // chain has no established client identity and is rejected.
        let ip=chain.into_iter().rev().find(|ip|!contains(&self.trusted,*ip)).ok_or(invalid)?;
        Ok(Identity{ip,forwarded:true})
    }
}
pub fn forwarding_header(name:&str)->bool{
    name.starts_with("x-forwarded-")||matches!(name,"forwarded"|"x-real-ip"|"cf-connecting-ip"|"true-client-ip"|"x-original-url"|"x-rewrite-url")
}
struct Bucket{tokens:f64,updated:Instant}
struct Shard{clients:HashMap<IpAddr,Bucket>,last_cleanup:Instant}
struct Limiter{rate:f64,burst:f64,capacity:usize,idle:Duration,hash:RandomState,shards:Vec<Mutex<Shard>>}
impl Limiter{
    fn new(c:RateConfig)->Result<Self,&'static str>{
        if !(1..=100_000).contains(&c.requests_per_second)||!(1..=100_000).contains(&c.burst)||
            !(64..=262_144).contains(&c.max_clients)||c.max_clients%SHARDS!=0{return Err("invalid access.rate: rate/burst 1..100000, max_clients 64..262144 multiple of 64")}
        let rate=f64::from(c.requests_per_second);let burst=f64::from(c.burst);
        let now=Instant::now();
        Ok(Self{rate,burst,capacity:c.max_clients/SHARDS,idle:Duration::from_secs_f64((burst/rate).max(60.0)),
            hash:RandomState::new(),shards:(0..SHARDS).map(|_|Mutex::new(Shard{clients:HashMap::new(),last_cleanup:now})).collect()})
    }
    fn check(&self,ip:IpAddr,now:Instant)->Result<(),Rejection>{
        let index=(self.hash.hash_one(ip) as usize)%SHARDS;
        // Never block a Tokio reactor on a contended shard. Fail closed under
        // contention rather than bypassing rate control.
        let mut shard=match self.shards[index].try_lock(){
            Ok(s)=>s,Err(TryLockError::WouldBlock)|Err(TryLockError::Poisoned(_))=>return Err(Rejection::Overloaded)
        };
        if !shard.clients.contains_key(&ip)&&shard.clients.len()>=self.capacity{
            if now.saturating_duration_since(shard.last_cleanup)>=Duration::from_secs(1){
                shard.clients.retain(|_,v|now.saturating_duration_since(v.updated)<self.idle);
                shard.last_cleanup=now;
            }
            if shard.clients.len()>=self.capacity{return Err(Rejection::Overloaded)}
        }
        let b=shard.clients.entry(ip).or_insert(Bucket{tokens:self.burst,updated:now});
        b.tokens=(b.tokens+now.saturating_duration_since(b.updated).as_secs_f64()*self.rate).min(self.burst);
        if now>b.updated{b.updated=now}
        if b.tokens<1.0{return Err(Rejection::RateLimited)}
        b.tokens-=1.0;Ok(())
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn cidrs(){
        for (cidr,ip,expected) in [("192.0.2.0/24","192.0.2.9",true),("192.0.2.0/24","192.0.3.9",false),("2001:db8::/32","2001:db8::1",true),("2001:db8::/32","::1",false),("0.0.0.0/0","::1",false),("::/0","192.0.2.1",false),("192.0.2.1","::ffff:192.0.2.1",true)]{
            assert_eq!(Cidr::parse(cidr).unwrap().matches(ip.parse().unwrap()),expected);
        }
        for bad in ["192.0.2.1/24","192.0.2.0/33","2001:db8::/129","::ffff:192.0.2.1/128","all"]{assert!(Cidr::parse(bad).is_err())}
    }
    #[test]fn buckets(){
        let l=Limiter::new(RateConfig{requests_per_second:2,burst:2,max_clients:64}).unwrap();
        let now=Instant::now();let ip="192.0.2.1".parse().unwrap();
        assert!(l.check(ip,now).is_ok());assert!(l.check(ip,now).is_ok());
        assert_eq!(l.check(ip,now),Err(Rejection::RateLimited));
        assert_eq!(l.check(ip,now+Duration::from_millis(499)),Err(Rejection::RateLimited));
        assert!(l.check(ip,now+Duration::from_millis(501)).is_ok());
        let index=(l.hash.hash_one(ip) as usize)%SHARDS;
        let _guard=l.shards[index].lock().unwrap();
        assert_eq!(l.check(ip,now),Err(Rejection::Overloaded));
    }
    #[test]fn trusted_scheme(){
        let p=Config{trusted_proxies:vec!["10.0.0.0/8".into()],forwarded:Forwarded::XForwardedFor,forwarded_scheme:true,..Default::default()}.compile().unwrap().unwrap();
        let mut h=HeaderMap::new();
        h.insert("x-forwarded-for","192.0.2.1".parse().unwrap());
        h.insert("x-forwarded-proto","https".parse().unwrap());
        let direct=p.evaluate("192.0.2.2".parse().unwrap(),&h).unwrap();
        let trusted=p.evaluate("10.1.2.3".parse().unwrap(),&h).unwrap();
        assert_eq!(p.scheme(direct,false,&h),Ok(false));
        assert_eq!(p.scheme(trusted,false,&h),Ok(true));
        h.append("x-forwarded-proto","http".parse().unwrap());
        assert_eq!(p.scheme(trusted,false,&h),Err(Rejection::InvalidForwarding));
    }
    #[test]fn trust_chain(){
        let p=Config{trusted_proxies:vec!["10.0.0.0/8".into()],forwarded:Forwarded::XForwardedFor,..Default::default()}.compile().unwrap().unwrap();
        let mut h=HeaderMap::new();
        h.insert("x-forwarded-for","192.0.2.1, 203.0.113.2, 10.1.2.3".parse().unwrap());
        assert_eq!(p.evaluate("10.2.3.4".parse().unwrap(),&h).unwrap().ip,"203.0.113.2".parse::<IpAddr>().unwrap());
        assert_eq!(p.evaluate("198.51.100.4".parse().unwrap(),&h).unwrap().ip,"198.51.100.4".parse::<IpAddr>().unwrap());
        h.append("x-forwarded-for","203.0.113.3".parse().unwrap());
        assert_eq!(p.evaluate("10.2.3.4".parse().unwrap(),&h).unwrap_err(),Rejection::InvalidForwarding);
    }
}
