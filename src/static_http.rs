//! Bounded static HTTP semantics; invoked only after confined routing and
//! admission. No PHP response modification or work on the PHP request path.
use crate::{Reply,admitted_body,routing};
use axum::{body::Body,http::{header,HeaderMap,HeaderValue,StatusCode,Response}};
use serde::Deserialize;
use std::{fs::{File,Metadata},io::{self,Read,Seek,SeekFrom},os::unix::fs::MetadataExt,sync::Arc,time::{Duration,SystemTime,UNIX_EPOCH}};
use tokio::sync::OwnedSemaphorePermit;
#[derive(Clone,Copy,Debug,Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub struct Policy{
    pub cache_max_age:u32,
}
impl Policy{
    pub fn validate(self)->Result<(),&'static str>{
        if self.cache_max_age>31_536_000{return Err("static.cache_max_age must be 0..31536000 seconds")}
        Ok(())
    }
}
#[derive(Debug)]
pub struct Request{
    head:bool,allowed:bool,if_none_match:Option<String>,if_none_match_present:bool,
    if_modified_since:Option<String>,range:Option<String>,if_range:Option<String>,if_range_present:bool,
}
fn single(headers:&HeaderMap,name:header::HeaderName)->Option<String>{
    let mut values=headers.get_all(name).iter();
    let first=values.next()?;
    if values.next().is_some()||first.as_bytes().len()>4096{return None}
    first.to_str().ok().map(str::to_owned)
}
impl Request{
    pub fn from_headers(headers:&HeaderMap,head:bool,allowed:bool)->Self{
        // Multiple If-None-Match lines form a list, within a strict total
        // budget. Invalid/present INM suppresses IMS per precedence.
        let mut tags=String::new();let mut valid=true;
        for v in headers.get_all(header::IF_NONE_MATCH).iter(){
            let Ok(v)=v.to_str()else{valid=false;break};
            if tags.len().saturating_add(v.len()).saturating_add(1)>4096{valid=false;break}
            if !tags.is_empty(){tags.push(',')}tags.push_str(v);
        }
        let present=headers.contains_key(header::IF_NONE_MATCH);
        Self{head,allowed,if_none_match:(valid&&present).then_some(tags),if_none_match_present:present,
            if_modified_since:single(headers,header::IF_MODIFIED_SINCE),range:single(headers,header::RANGE),
            if_range:single(headers,header::IF_RANGE),if_range_present:headers.contains_key(header::IF_RANGE)}
    }
}
// Weak metadata validator, not a content digest. ctime detects ordinary
// in-place edits even if mtime is restored; identity includes inode/device.
// Never use this weak validator as a strong If-Range validator.
fn etag(m:&Metadata)->String{
    format!("W/\"{:x}-{:x}-{:x}-{:x}-{:x}-{:x}-{:x}\"",m.dev(),m.ino(),m.len(),m.mtime(),m.mtime_nsec(),m.ctime(),m.ctime_nsec())
}
fn same(a:&Metadata,b:&Metadata)->bool{
    a.dev()==b.dev()&&a.ino()==b.ino()&&a.len()==b.len()&&a.mtime()==b.mtime()&&a.mtime_nsec()==b.mtime_nsec()&&a.ctime()==b.ctime()&&a.ctime_nsec()==b.ctime_nsec()
}
fn weak_match(value:&str,current:&str)->bool{
    let value=value.trim();
    if value=="*"{return true}
    // Parse quoted opaque tags without splitting commas inside a tag.
    let mut rest=value;let mut matched=false;
    let current=current.strip_prefix("W/").unwrap_or(current);
    loop{
        rest=rest.trim_start();
        let r=rest.strip_prefix("W/").unwrap_or(rest);
        let Some(quoted)=r.strip_prefix('"')else{return false};
        let Some(end)=quoted.find('"')else{return false};
        let opaque=&quoted[..end];
        if opaque.bytes().any(|b|b<=32||b==127){return false}
        if &r[..end+2]==current{matched=true}
        rest=r[end+2..].trim_start();
        if rest.is_empty(){return matched}
        let Some(next)=rest.strip_prefix(',')else{return false};
        rest=next;
    }
}
fn seconds(t:SystemTime)->Option<SystemTime>{
    UNIX_EPOCH.checked_add(Duration::from_secs(t.duration_since(UNIX_EPOCH).ok()?.as_secs()))
}
#[derive(Debug,PartialEq,Eq)]
enum Range{Ignore,Unsatisfiable,Bytes(u64,u64)}
fn range(value:&str,len:u64)->Range{
    let Some((unit,spec))=value.trim().split_once('=')else{return Range::Ignore};
    if !unit.eq_ignore_ascii_case("bytes")||spec.contains(','){return Range::Ignore}
    let Some((a,b))=spec.split_once('-')else{return Range::Ignore};
    let parse=|s:&str|->Option<u64>{(!s.is_empty()&&s.bytes().all(|b|b.is_ascii_digit())).then(||s.parse().ok()).flatten()};
    if a.is_empty(){
        let Some(n)=parse(b)else{return Range::Ignore};
        if n==0||len==0{return Range::Unsatisfiable}
        return Range::Bytes(len.saturating_sub(n),len-1)
    }
    let Some(start)=parse(a)else{return Range::Ignore};
    let end=if b.is_empty(){u64::MAX}else{let Some(end)=parse(b)else{return Range::Ignore};end};
    if end<start{return Range::Ignore}
    if start>=len{return Range::Unsatisfiable}
    Range::Bytes(start,end.min(len-1))
}
fn bad()->io::Error{io::Error::from(io::ErrorKind::InvalidData)}
pub fn serve(root:&File,path:&str,mime:&str,req:Request,policy:Policy,permit:OwnedSemaphorePermit)->io::Result<Reply>{
    let mut file=routing::open_regular(root,path)?;
    let meta=file.metadata()?;
    let len=meta.len();
    // Preserve the existing full-file safety ceiling, including HEAD.
    if len>routing::MAX_STATIC as u64{return Err(bad())}
    if !req.allowed{
        return Ok(Response::builder().status(StatusCode::METHOD_NOT_ALLOWED).header(header::ALLOW,"GET, HEAD").body(Body::empty()).unwrap())
    }
    let now=seconds(SystemTime::now()).ok_or_else(bad)?;
    let modified=meta.modified().ok().and_then(seconds).filter(|m|*m<=now);
    let tag=etag(&meta);
    let age=if mime.starts_with("text/html"){0}else{policy.cache_max_age};
    let cache=if age==0{"no-cache".to_owned()}else{format!("max-age={age}")};
    let mut res=Response::builder().header(header::CONTENT_TYPE,mime)
        .header(header::X_CONTENT_TYPE_OPTIONS,"nosniff").header(header::ACCEPT_RANGES,"bytes")
        .header(header::ETAG,&tag).header(header::CACHE_CONTROL,cache)
        .header(header::EXPIRES,httpdate::fmt_http_date(now+Duration::from_secs(age.into())));
    if let Some(m)=modified{res=res.header(header::LAST_MODIFIED,httpdate::fmt_http_date(m))}
    let not_modified=if req.if_none_match_present{req.if_none_match.as_deref().is_some_and(|s|weak_match(s,&tag))}
        else{req.if_modified_since.as_deref().and_then(|s|httpdate::parse_http_date(s).ok()).zip(modified).is_some_and(|(since,m)|m<=since)};
    if not_modified{
        return Ok(res.status(StatusCode::NOT_MODIFIED).body(Body::empty()).unwrap())
    }
    // HEAD ignores Range. Weak ETags cannot satisfy If-Range. Conservatively
    // accept a date only if exact and at least 60s older than response time.
    let range_allowed=!req.head&&(!req.if_range_present||req.if_range.as_deref().and_then(|s|httpdate::parse_http_date(s).ok())
        .zip(modified).is_some_and(|(date,m)|date==m&&now.duration_since(m).is_ok_and(|d|d>=Duration::from_secs(60))));
    let selected=if range_allowed{req.range.as_deref().map(|v|range(v,len)).unwrap_or(Range::Ignore)}else{Range::Ignore};
    let (start,count)=match selected{
        Range::Unsatisfiable=>return Ok(res.status(StatusCode::RANGE_NOT_SATISFIABLE)
            .header(header::CONTENT_RANGE,format!("bytes */{len}")).header(header::CONTENT_LENGTH,"0").body(Body::empty()).unwrap()),
        Range::Bytes(a,b)=>{
            res=res.status(StatusCode::PARTIAL_CONTENT).header(header::CONTENT_RANGE,format!("bytes {a}-{b}/{len}"));
            (a,b-a+1)
        },
        Range::Ignore=>(0,len)
    };
    let mut data=Vec::new();
    if !req.head{
        file.seek(SeekFrom::Start(start))?;
        data=Vec::with_capacity(count as usize);
        (&mut file).take(count).read_to_end(&mut data)?;
        if data.len() as u64!=count||!same(&meta,&file.metadata()?){return Err(bad())}
    }
    Ok(res.header(header::CONTENT_LENGTH,count.to_string()).body(admitted_body(data,Arc::new(permit))).unwrap())
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn ranges(){
        assert_eq!(range("bytes=2-5",10),Range::Bytes(2,5));
        assert_eq!(range("bytes=8-",10),Range::Bytes(8,9));
        assert_eq!(range("bytes=-3",10),Range::Bytes(7,9));
        assert_eq!(range("bytes=-99",10),Range::Bytes(0,9));
        assert_eq!(range("bytes=10-",10),Range::Unsatisfiable);
        assert_eq!(range("bytes=0-1",0),Range::Unsatisfiable);
        assert_eq!(range("bytes=1-0",10),Range::Ignore);
        assert_eq!(range("bytes=1-2,4-5",10),Range::Ignore);
        assert_eq!(range("other=1-2",10),Range::Ignore);
    }
    #[test]fn tags(){
        let tag="W/\"abc\"";
        assert!(weak_match("\"no,other\", W/\"abc\"",tag));
        assert!(weak_match("\"abc\"",tag));
        assert!(weak_match("*",tag));
        assert!(!weak_match("W/\"abc\", invalid",tag));
        assert!(!weak_match("W/\"abcd\"",tag));
        assert!(!weak_match("\"abc\",",tag));
    }
}
