//! Conservative per-process public HTTP cache. No request buffering or PHP
//! integration in this module; callers supply only complete bounded responses.
use axum::http::{HeaderMap,HeaderName,Method,StatusCode,header};
use std::{collections::{HashMap,BTreeMap},sync::{Arc,Mutex,atomic::{AtomicU64,Ordering}},time::{Duration,Instant}};
use regex::{Regex,RegexBuilder};
const MAX_KEY:usize=8192;
const MAX_TTL:u64=86400;
const MAX_RULES:usize=64;
const MAX_HEADER_BYTES:usize=16384;
enum Match{Exact(String),Prefix(String),Regex(Regex)}
impl Match{
    fn matches(&self,path:&str)->bool{
        match self{
            Self::Exact(p)=>path==p,
            Self::Prefix(p)=>path.starts_with(p)&&(p.ends_with('/')||path.len()==p.len()||path.as_bytes().get(p.len())==Some(&b'/')),
            Self::Regex(r)=>r.is_match(path),
        }
    }
}
struct Rule{matcher:Match,ttl:Option<u64>}
#[derive(Default)]
pub struct Rules{enabled:bool,rules:Vec<Rule>,seen_on:bool,header_veto:Option<Arc<Vec<HeaderName>>>}
impl Rules{
    pub fn add(&mut self,t:&[String])->Result<(), &'static str>{
        if t.first().is_some_and(|s|s=="Cache"){
            if t.len()==2&&matches!(t[1].as_str(),"On"|"Off"){
                if self.seen_on{return Err("E_CACHE_DUPLICATE")}
                self.seen_on=true;self.enabled=t[1]=="On";return Ok(())
            }
            if t.get(1).is_some_and(|s|s=="Headers"){return Err("E_CACHE_HEADERS_REMOVED")}
        }
        let deny=t.first().is_some_and(|s|s=="NoCache");
        if deny&&t.get(1).is_some_and(|s|s=="Header"){
            if t.len()!=3||t[2].len()>128{return Err("E_CACHE_HEADER")}
            let name=HeaderName::from_bytes(t[2].as_bytes()).map_err(|_|"E_CACHE_HEADER")?;
            let list=Arc::make_mut(self.header_veto.get_or_insert_with(||Arc::new(Vec::new())));
            if list.contains(&name){return Err("E_CACHE_DUPLICATE")}
            if self.rules.len()+list.len()>=MAX_RULES{return Err("E_CACHE_LIMIT")}
            list.push(name);return Ok(())
        }
        if t.len()!=if deny{3}else{4}{return Err("E_CACHE_ARGUMENTS")}
        if self.rules.len()+self.header_veto.as_ref().map_or(0,|v|v.len())>=MAX_RULES{return Err("E_CACHE_LIMIT")}
        let p=&t[2];
        let matcher=match t[1].as_str(){
            "Exact"|"Prefix"=>{
                if p.len()>1024||crate::routing::normalize(p).as_deref()!=Some(p.as_str()){return Err("E_CACHE_PATH")}
                if t[1]=="Exact"{Match::Exact(p.clone())}else{Match::Prefix(p.clone())}
            },
            "Match"=>{
                if p.len()>1024||p.is_empty(){return Err("E_CACHE_PATTERN")}
                Match::Regex(RegexBuilder::new(p).size_limit(128*1024).dfa_size_limit(128*1024).nest_limit(32).build().map_err(|_|"E_CACHE_PATTERN")?)
            },
            _=>return Err("E_CACHE_MATCH"),
        };
        let ttl=if deny{None}else{Some(t[3].strip_prefix("TTL=").and_then(|v|v.parse::<u64>().ok()).filter(|v|(1..=MAX_TTL).contains(v)).ok_or("E_CACHE_TTL")?)};
        self.rules.push(Rule{matcher,ttl});Ok(())
    }
    pub fn active(&self)->bool{self.enabled&&self.rules.iter().any(|r|r.ttl.is_some())}
    pub fn header_denied(&self,h:&HeaderMap)->bool{
        self.header_veto.as_ref().is_some_and(|names|names.iter().any(|n|h.contains_key(n)))
    }
    pub fn response_veto(&self)->Option<Arc<Vec<HeaderName>>>{self.header_veto.clone()}
    pub fn denied(&self,paths:&[&str])->bool{
        self.rules.iter().any(|r|r.ttl.is_none()&&paths.iter().any(|p|r.matcher.matches(p)))
    }
    /// Explicit exact > longest prefix > unique regex. Ambiguity bypasses.
    pub fn select(&self,original:&str,effective:&str)->Option<Eligibility>{
        if !self.active()||self.denied(&[original,effective]){return None}
        let mut best=None;let mut ambiguous=false;
        for r in &self.rules{
            let Some(ttl)=r.ttl else{continue};
            if !r.matcher.matches(original){continue}
            let rank=match &r.matcher{Match::Exact(_)=>(3,0),Match::Prefix(p)=>(2,p.len()),Match::Regex(_)=>(1,0)};
            match best{
                None=>{best=Some((rank,ttl));ambiguous=false;},
                Some((old,_)) if rank>old=>{best=Some((rank,ttl));ambiguous=false;},
                Some((old,_)) if rank==old=>ambiguous=true,
                _=>{},
            }
        }
        if ambiguous{return None}
        if let Some((_,ttl))=best{return Some(Eligibility::Explicit(ttl))}
        None
    }
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum Eligibility{Explicit(u64)}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum RequestMode{Bypass,Refresh,Normal}
fn directives(headers:&HeaderMap)->Option<Control>{
    let mut c=Control::default();
    for value in headers.get_all(header::CACHE_CONTROL){
        let s=value.to_str().ok()?;
        // Conservative subset: reject quoted/ambiguous or unknown directives.
        for item in s.split(','){
            let (key,val)=item.trim().split_once('=').map_or((item.trim(),None),|(k,v)|(k.trim(),Some(v.trim())));
            let key=key.to_ascii_lowercase();
            match (key.as_str(),val){
                ("no-store",None)=>c.no_store=true,
                ("private",_)=>c.private=true,
                ("no-cache",_)=>c.no_cache=true,
                ("public",None)=>c.public=true,
                ("max-age",Some(v))=>{if c.max_age.is_some(){return None}c.max_age=Some(v.parse().ok()?);},
                ("s-maxage",Some(v))=>{if c.shared_age.is_some(){return None}c.shared_age=Some(v.parse().ok()?);},
                ("must-revalidate"|"proxy-revalidate"|"immutable"|"no-transform",None)=>{},
                _=>return None,
            }
        }
    }
    Some(c)
}
#[derive(Default)]
struct Control{no_store:bool,private:bool,no_cache:bool,public:bool,max_age:Option<u64>,shared_age:Option<u64>}
pub fn request_mode(method:&Method,h:&HeaderMap)->RequestMode{
    if *method!=Method::GET||[
        "authorization","proxy-authorization","cookie","range","if-range","if-match","if-none-match","if-modified-since","if-unmodified-since","transfer-encoding","expect","upgrade","x-forwarded-user","x-api-key","x-auth-token"
    ].iter().any(|n|h.contains_key(*n)){return RequestMode::Bypass}
    if h.get(header::CONTENT_LENGTH).is_some_and(|v|v.as_bytes()!=b"0"){return RequestMode::Bypass}
    let Some(c)=directives(h)else{return RequestMode::Bypass};
    if c.no_store||c.private{return RequestMode::Bypass}
    if c.no_cache||c.max_age==Some(0)||h.contains_key(header::PRAGMA){return RequestMode::Refresh}
    // Other request freshness preferences are not implemented.
    if c.max_age.is_some()||c.shared_age.is_some()||c.public{return RequestMode::Bypass}
    RequestMode::Normal
}
/// A first deliberately narrow response contract: no cookies, Vary, encoding,
/// trailers, partial content or non-200. Explicit rules require an anonymous
/// route and explicit public response intent.
// Only a narrow, explicitly keyed request-header subset is eligible.
// Unknown headers may carry application-specific authentication or routing.
pub fn request_variant(h:&HeaderMap,protocol:&str)->Option<String>{
    let mut out=String::from(protocol);
    for n in h.keys(){
        if !matches!(n.as_str(),"host"|"connection"|"cache-control"|"pragma"|"content-length"|"accept"|"accept-language"|"accept-encoding"|"user-agent"){return None}
    }
    for n in ["accept","accept-language","accept-encoding","user-agent"]{
        for v in h.get_all(n){
            let v=v.to_str().ok()?;
            if v.len()>2048{return None}
            out.push_str(n);out.push(':');out.push_str(&v.len().to_string());out.push(':');out.push_str(v);out.push(';');
            if out.len()>4096{return None}
        }
    }
    Some(out)
}
pub fn response_ttl(eligibility:Eligibility,status:StatusCode,h:&HeaderMap)->Option<Duration>{
    if status!=StatusCode::OK||["set-cookie","set-cookie2","authorization","proxy-authorization","x-api-key","x-auth-token","vary","content-encoding","content-range","trailer","age","expires","pragma","www-authenticate"].iter().any(|n|h.contains_key(*n)){return None}
    if h.iter().map(|(k,v)|k.as_str().len()+v.as_bytes().len()+32).sum::<usize>()>MAX_HEADER_BYTES{return None}
    let c=directives(h)?;
    if c.private||c.no_store||c.no_cache{return None}
    // Require explicit public intent even for a path allowlist in this first
    // live implementation. An incorrectly selected private route is not safe.
    if !c.public{return None}
    let ttl=match eligibility{
        Eligibility::Explicit(n)=>n.min(c.shared_age.or(c.max_age).unwrap_or(n)),
    };
    (ttl>0).then(||Duration::from_secs(ttl))
}
#[derive(Hash,Eq,PartialEq,Clone,Debug)]
pub struct Key{authority:String,raw:String,effective:String,query:Option<String>,original_query:Option<String>,variant:String}
impl Key{
    pub fn new(authority:&str,raw:&str,effective:&str,query:Option<&str>)->Option<Self>{
        if authority.is_empty()||authority.len()>300||raw.len()+effective.len()+query.map_or(0,str::len)+authority.len()>MAX_KEY{return None}
        Some(Self{authority:authority.to_owned(),raw:raw.into(),effective:effective.into(),query:query.map(str::to_owned),original_query:None,variant:String::new()})
    }
    pub fn with_request(mut self,original_query:Option<&str>,variant:String)->Option<Self>{
        self.original_query=original_query.map(str::to_owned);self.variant=variant;
        (self.charge()<=MAX_KEY).then_some(self)
    }
    fn charge(&self)->usize{self.authority.len()+self.raw.len()+self.effective.len()+self.query.as_ref().map_or(0,String::len)+self.original_query.as_ref().map_or(0,String::len)+self.variant.len()+256}
}
pub struct Ticket{pub cache:Arc<Cache>,pub key:Key,pub epoch:u64,pub eligibility:Eligibility,pub response_veto:Option<Arc<Vec<HeaderName>>>}
impl Ticket{
    pub fn response_denied(&self,h:&HeaderMap)->bool{self.response_veto.as_ref().is_some_and(|names|names.iter().any(|n|h.contains_key(n)))}
}
pub struct Value{pub headers:HeaderMap,pub body:Arc<[u8]>,stored:Instant,expiry:Instant,charge:usize,sequence:u64}
impl Value{pub fn age(&self,now:Instant)->u64{now.saturating_duration_since(self.stored).as_secs()}}
struct Inner{epoch:u64,bytes:usize,items:HashMap<Key,Arc<Value>>,order:BTreeMap<u64,Key>,sequence:u64}
impl Inner{
    fn remove(&mut self,key:&Key){if let Some(v)=self.items.remove(key){self.bytes-=v.charge;self.order.remove(&v.sequence);}}
}
pub struct Cache{epoch:AtomicU64,inner:Mutex<Inner>,max_bytes:usize,max_entries:usize,max_body:usize}
impl Cache{
    pub fn new(max_bytes:usize,max_entries:usize,max_body:usize)->Self{
        Self{epoch:AtomicU64::new(0),inner:Mutex::new(Inner{epoch:0,bytes:0,items:HashMap::new(),order:BTreeMap::new(),sequence:0}),max_bytes,max_entries,max_body}
    }
    pub fn epoch(&self)->Option<u64>{Some(self.epoch.load(Ordering::Acquire))}
    pub fn get(&self,key:&Key,epoch:u64,now:Instant)->Option<Arc<Value>>{
        let mut i=self.inner.lock().ok()?;
        if i.epoch!=epoch{return None}
        let value=i.items.get(key)?.clone();
        if now>=value.expiry{i.remove(key);return None}
        Some(value)
    }
    pub fn refresh(&self,key:&Key,epoch:u64)->Option<u64>{
        let mut i=self.inner.lock().ok()?;
        if i.epoch!=epoch{return None}
        i.epoch=i.epoch.checked_add(1)?;
        self.epoch.store(i.epoch,Ordering::Release);
        i.remove(key);
        Some(i.epoch)
    }
    pub fn clear(&self)->bool{
        let Ok(mut i)=self.inner.lock()else{return false};
        let Some(next)=i.epoch.checked_add(1)else{return false};
        i.epoch=next;self.epoch.store(next,Ordering::Release);i.items.clear();i.order.clear();i.bytes=0;true
    }
    /// All raw/effective variants of one normalized concrete path. Global
    /// epoch fences in-flight fills even when only a single URL was purged.
    pub fn purge(&self,path:&str)->bool{
        if crate::routing::normalize(path).as_deref()!=Some(path){return false}
        let Ok(mut i)=self.inner.lock()else{return false};
        let Some(next)=i.epoch.checked_add(1)else{return false};
        i.epoch=next;self.epoch.store(next,Ordering::Release);
        let removed:Vec<_>=i.items.keys().filter(|k|crate::routing::normalize(&k.raw).as_deref()==Some(path)||k.effective==path).cloned().collect();
        for key in removed{i.remove(&key);}
        true
    }
    pub fn insert(&self,key:Key,epoch:u64,headers:HeaderMap,body:Arc<[u8]>,ttl:Duration,now:Instant)->bool{
        if body.len()>self.max_body||ttl.is_zero()||ttl.as_secs()>MAX_TTL{return false}
        let charge=key.charge().saturating_mul(2)+body.len()+headers.iter().map(|(k,v)|k.as_str().len()+v.as_bytes().len()+64).sum::<usize>();
        if charge>self.max_bytes||self.max_entries==0{return false}
        let Some(expiry)=now.checked_add(ttl)else{return false};
        let Ok(mut i)=self.inner.lock()else{return false};
        if i.epoch!=epoch{return false}
        let Some(sequence)=i.sequence.checked_add(1)else{return false};
        i.sequence=sequence;
        i.remove(&key);
        // One index record per live entry, no tombstones. O(log n) eviction
        // instead of searching every entry under the request-path mutex.
        while i.bytes+charge>self.max_bytes||i.items.len()>=self.max_entries{
            let Some(old)=i.order.first_key_value().map(|(_,k)|k.clone())else{return false};
            i.remove(&old);
        }
        i.order.insert(sequence,key.clone());
        i.items.insert(key,Arc::new(Value{headers,body,stored:now,expiry,charge,sequence}));i.bytes+=charge;true
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    fn add(r:&mut Rules,s:&str){r.add(&s.split_whitespace().map(str::to_owned).collect::<Vec<_>>()).unwrap()}
    #[test]fn precedence_and_veto(){
        let mut r=Rules::default();add(&mut r,"Cache Exact /products TTL=60");
        assert_eq!(r.select("/products","/index.php"),None);
        add(&mut r,"Cache On");add(&mut r,"Cache Prefix /products TTL=30");add(&mut r,"Cache Match ^/products/.*$ TTL=120");
        add(&mut r,"NoCache Exact /products/availability");add(&mut r,"NoCache Prefix /private");
        assert_eq!(r.select("/products","/index.php"),Some(Eligibility::Explicit(60)));
        assert_eq!(r.select("/products/1","/index.php"),Some(Eligibility::Explicit(30)));
        assert_eq!(r.select("/productsXYZ","/index.php"),None);
        assert_eq!(r.select("/products/availability","/index.php"),None);
        assert_eq!(r.select("/products","/private/x"),None);
        add(&mut r,"Cache Prefix /products TTL=70");
        assert_eq!(r.select("/products/1","/index.php"),None);
    }
    #[test]fn header_veto(){
        let mut h=HeaderMap::new();
        assert_eq!(request_mode(&Method::GET,&h),RequestMode::Normal);
        h.insert(header::COOKIE,"x=1".parse().unwrap());assert_eq!(request_mode(&Method::GET,&h),RequestMode::Bypass);
        h.clear();h.insert(header::CACHE_CONTROL,"no-cache".parse().unwrap());assert_eq!(request_mode(&Method::GET,&h),RequestMode::Refresh);
        h.insert(header::CACHE_CONTROL,"no-store".parse().unwrap());assert_eq!(request_mode(&Method::GET,&h),RequestMode::Bypass);
        assert_eq!(response_ttl(Eligibility::Explicit(60),StatusCode::OK,&h),None);
        h.clear();assert_eq!(response_ttl(Eligibility::Explicit(60),StatusCode::OK,&h),None);
        h.insert(header::CACHE_CONTROL,"public, max-age=90, s-maxage=20".parse().unwrap());
        assert_eq!(response_ttl(Eligibility::Explicit(60),StatusCode::OK,&h),Some(Duration::from_secs(20)));
        h.insert(header::SET_COOKIE,"session=secret".parse().unwrap());assert_eq!(response_ttl(Eligibility::Explicit(60),StatusCode::OK,&h),None);
    }
    #[test]fn epoch_expiry_budget_and_isolation(){
        let a=Cache::new(4096,2,512);let b=Cache::new(4096,2,512);
        let key=Key::new("a.test","/products","/index.php",Some("a=1")).unwrap();
        let alias=Key::new("a.test","/%70roducts","/index.php",Some("a=2")).unwrap();
        let other=Key::new("b.test","/products","/index.php",Some("a=1")).unwrap();
        let now=Instant::now();let ttl=Duration::from_secs(1);
        assert!(a.insert(key.clone(),0,HeaderMap::new(),Arc::from(&b"hello"[..]),ttl,now));
        assert!(a.insert(alias.clone(),0,HeaderMap::new(),Arc::from(&b"alias"[..]),ttl,now));
        assert!(b.get(&key,0,now).is_none()&&a.get(&other,0,now).is_none());
        assert!(a.purge("/products"));
        assert!(a.get(&key,1,now).is_none()&&a.get(&alias,1,now).is_none());
        assert!(!a.insert(key.clone(),0,HeaderMap::new(),Arc::from(&b"stale"[..]),ttl,now));
        assert!(a.insert(key.clone(),1,HeaderMap::new(),Arc::from(&b"new"[..]),ttl,now));
        assert!(a.get(&key,1,now+ttl).is_none());
        assert!(!a.insert(key,1,HeaderMap::new(),Arc::from(vec![0;513]),ttl,now));
        assert!(a.clear());assert_eq!(a.epoch(),Some(2));
    }

    #[test]fn eviction_index_stays_bounded(){
        let cache=Cache::new(1024*1024,2,512);
        let now=Instant::now();let ttl=Duration::from_secs(60);
        let key=|n:u32|Key::new("a.test","/items","/index.php",Some(&n.to_string())).unwrap();
        for n in 0..1000{
            assert!(cache.insert(key(n),0,HeaderMap::new(),Arc::from(&b"x"[..]),ttl,now));
            let i=cache.inner.lock().unwrap();
            assert_eq!(i.order.len(),i.items.len());assert!(i.items.len()<=2);
            assert_eq!(i.bytes,i.items.values().map(|v|v.charge).sum::<usize>());
        }
        assert!(cache.get(&key(997),0,now).is_none());
        assert!(cache.get(&key(998),0,now).is_some());
        assert!(cache.refresh(&key(998),0).is_some());
        assert!(cache.get(&key(998),1,now).is_none());
        assert!(cache.purge("/items"));
        let i=cache.inner.lock().unwrap();assert!(i.order.is_empty()&&i.items.is_empty()&&i.bytes==0);
    }

    #[test]fn explicit_header_veto(){
        let mut r=Rules::default();add(&mut r,"Cache On");add(&mut r,"Cache Exact /public TTL=60");
        add(&mut r,"NoCache Header X-JWT");add(&mut r,"NoCache Header Accept-Language");
        let mut h=HeaderMap::new();
        assert!(!r.header_denied(&h));
        h.insert("x-jwt","fixture".parse().unwrap());assert!(r.header_denied(&h));
        h.clear();h.insert("accept-language","".parse().unwrap());assert!(r.header_denied(&h));
        assert_eq!(r.select("/public","/index.php"),Some(Eligibility::Explicit(60)));
        let t=Ticket{cache:Arc::new(Cache::new(4096,2,512)),key:Key::new("a.test","/public","/index.php",None).unwrap(),epoch:0,eligibility:Eligibility::Explicit(60),response_veto:r.response_veto()};
        assert!(t.response_denied(&h));h.clear();assert!(!t.response_denied(&h));
        for bad in ["NoCache Header x-jwt","NoCache Header X-JWT extra","NoCache Header X:JWT","NoCache Header"]{
            assert!(r.add(&bad.split_whitespace().map(str::to_owned).collect::<Vec<_>>()).is_err(),"{bad}");
        }
        h.insert(header::CACHE_CONTROL,"public, s-maxage=60".parse().unwrap());
        h.insert(header::AUTHORIZATION,"Bearer fixture".parse().unwrap());
        assert_eq!(response_ttl(Eligibility::Explicit(60),StatusCode::OK,&h),None);
    }

    #[test]fn explicit_routes_only(){
        let mut r=Rules::default();add(&mut r,"Cache On");
        assert!(!r.active());
        assert_eq!(r.select("/unconfigured","/index.php"),None);
        add(&mut r,"Cache Prefix /products TTL=60");
        assert!(r.active());
        assert_eq!(r.select("/products/1","/index.php"),Some(Eligibility::Explicit(60)));
        assert_eq!(r.select("/unconfigured","/index.php"),None);
        add(&mut r,"NoCache Exact /products/availability");
        assert_eq!(r.select("/products/availability","/index.php"),None);
        for directive in ["Cache Headers On","Cache Headers Off"]{
            assert_eq!(r.add(&directive.split_whitespace().map(str::to_owned).collect::<Vec<_>>()),Err("E_CACHE_HEADERS_REMOVED"));
        }
    }
}
