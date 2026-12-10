//! Bounded static HTTP semantics; invoked only after confined routing and
//! admission. No PHP response modification or work on the PHP request path.
use crate::{Reply,admitted_body,routing};
use axum::{body::{Body,Bytes},http::{header,HeaderMap,StatusCode,Response}};
use serde::Deserialize;
use std::{fs::{File,Metadata},io::{self,Write},os::unix::fs::{FileExt,MetadataExt},sync::{Arc,OnceLock},time::{Duration,Instant,SystemTime,UNIX_EPOCH}};
use tokio::sync::{OwnedSemaphorePermit,Semaphore};
const CHUNK:usize=64*1024;
const COMPRESS_MIN:u64=256;
const COMPRESS_MAX:u64=1024*1024;
const COMPRESS_SLOTS:usize=4;
static COMPRESS_ADMISSION:OnceLock<Arc<Semaphore>>=OnceLock::new();
#[derive(Clone,Copy,Debug,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub struct Policy{
    pub cache_max_age:u32,
    pub max_file_mib:u32,
    pub stream_timeout_seconds:u32,
    pub gzip:bool,
    pub brotli:bool,
    pub precompressed:bool,
}
impl Default for Policy{
    fn default()->Self{Self{cache_max_age:0,max_file_mib:1024,stream_timeout_seconds:900,gzip:false,brotli:false,precompressed:true}}
}
impl Policy{
    pub fn validate(self)->Result<(),&'static str>{
        if self.cache_max_age>31_536_000{return Err("static.cache_max_age must be 0..31536000 seconds")}
        if !(1..=16384).contains(&self.max_file_mib){return Err("static.max_file_mib must be 1..16384")}
        if !(30..=3600).contains(&self.stream_timeout_seconds){return Err("static.stream_timeout_seconds must be 30..3600")}
        Ok(())
    }
    fn max_bytes(self)->u64{u64::from(self.max_file_mib)*1024*1024}
}
#[derive(Debug)]
pub struct Request{
    head:bool,allowed:bool,if_none_match:Option<String>,if_none_match_present:bool,
    if_modified_since:Option<String>,range:Option<String>,range_present:bool,if_range:Option<String>,if_range_present:bool,
    encodings:Encodings,
}
fn single(headers:&HeaderMap,name:header::HeaderName)->Option<String>{
    let mut values=headers.get_all(name).iter();
    let first=values.next()?;
    if values.next().is_some()||first.as_bytes().len()>4096{return None}
    first.to_str().ok().map(str::to_owned)
}
impl Request{
    pub fn from_headers(headers:&HeaderMap,head:bool,allowed:bool,policy:Policy)->Self{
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
            if_modified_since:single(headers,header::IF_MODIFIED_SINCE),range:single(headers,header::RANGE),range_present:headers.contains_key(header::RANGE),
            if_range:single(headers,header::IF_RANGE),if_range_present:headers.contains_key(header::IF_RANGE),
            encodings:Encodings::parse(headers,policy)}
    }
}
// Weak metadata validator, not a content digest. ctime detects ordinary
// in-place edits even if mtime is restored; identity includes inode/device.
// Never use this weak validator as a strong If-Range validator.
fn metadata_id(m:&Metadata)->String{
    format!("{:x}-{:x}-{:x}-{:x}-{:x}-{:x}-{:x}",m.dev(),m.ino(),m.len(),m.mtime(),m.mtime_nsec(),m.ctime(),m.ctime_nsec())
}
fn etag(source:&Metadata,encoding:Encoding,variant:Option<&Metadata>)->String{
    // Distinguish identity, encoded on demand and precompressed file bytes.
    // Encoder revision is included so a future encoder configuration change
    // can invalidate the dynamic representation's weak validator.
    let id=metadata_id(source);
    match variant{
        Some(m)=>format!("W/\"{id}-{}-pre-{}\"",encoding.name(),metadata_id(m)),
        None=>format!("W/\"{id}-{}-v1\"",encoding.name()),
    }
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

#[derive(Clone,Copy,Debug,PartialEq,Eq)]
enum Encoding{Identity,Gzip,Br}
impl Encoding{
    fn name(self)->&'static str{match self{Self::Identity=>"identity",Self::Gzip=>"gzip",Self::Br=>"br"}}
    fn suffix(self)->&'static str{match self{Self::Identity=>"",Self::Gzip=>".gz",Self::Br=>".br"}}
}
#[derive(Clone,Copy,Debug)]
struct Encodings{identity:u16,gzip:u16,br:u16}
fn qvalue(value:&str)->Option<u16>{
    let (int,frac)=value.trim().split_once('.').unwrap_or((value.trim(),""));
    if !matches!(int,"0"|"1")||frac.len()>3||!frac.bytes().all(|b|b.is_ascii_digit()){return None}
    let fraction=frac.bytes().enumerate().map(|(i,b)|u16::from(b-b'0')*[100,10,1][i]).sum::<u16>();
    if int=="1"{(fraction==0).then_some(1000)}else{Some(fraction)}
}
impl Encodings{
    fn parse(headers:&HeaderMap,policy:Policy)->Self{
        // Absent field: prefer identity. Keep explicit identity exclusion
        // meaningful even when compression is disabled for this site.
        let identity_only=Self{identity:1000,gzip:0,br:0};
        let mut identity=None::<u16>;let mut gzip=None::<u16>;let mut br=None::<u16>;let mut wildcard=None::<u16>;
        let mut total=0usize;
        for field in headers.get_all(header::ACCEPT_ENCODING).iter(){
            total=total.saturating_add(field.as_bytes().len()+1);
            if total>4096{return identity_only}
            let Ok(field)=field.to_str()else{return identity_only};
            for item in field.split(','){
                let mut parts=item.trim().split(';');
                let name=parts.next().unwrap_or("").trim();
                if name.is_empty(){continue}
                let q=match parts.next(){
                    None=>1000,
                    Some(parameter)=>{
                        let Some((key,value))=parameter.trim().split_once('=')else{continue};
                        if !key.trim().eq_ignore_ascii_case("q")||parts.next().is_some(){continue}
                        let Some(q)=qvalue(value)else{continue};q
                    }
                };
                let slot=if name.eq_ignore_ascii_case("identity"){&mut identity}
                    else if name.eq_ignore_ascii_case("gzip"){&mut gzip}
                    else if name.eq_ignore_ascii_case("br"){&mut br}
                    else if name=="*"{&mut wildcard}else{continue};
                // Conflicting duplicate tokens are conservatively minimized.
                *slot=Some(slot.map_or(q,|old|old.min(q)));
            }
        }
        Self{
            identity:identity.unwrap_or(if wildcard==Some(0){0}else{1000}),
            gzip:if policy.gzip{gzip.or(wildcard).unwrap_or(0)}else{0},
            br:if policy.brotli{br.or(wildcard).unwrap_or(0)}else{0},
        }
    }
    fn quality(self,e:Encoding)->u16{match e{Encoding::Identity=>self.identity,Encoding::Gzip=>self.gzip,Encoding::Br=>self.br}}
}
fn compressible(mime:&str)->bool{
    mime.starts_with("text/")||matches!(mime,"application/json"|"application/manifest+json"|"application/wasm"|"image/svg+xml")
}
fn read_exact(file:&File,meta:&Metadata,offset:u64,count:usize)->io::Result<Vec<u8>>{
    if !same(meta,&file.metadata()?){return Err(bad())}
    let mut data=vec![0;count];
    file.read_exact_at(&mut data,offset)?;
    if !same(meta,&file.metadata()?){return Err(bad())}
    Ok(data)
}
fn compress(data:&[u8],encoding:Encoding)->io::Result<Vec<u8>>{
    match encoding{
        Encoding::Gzip=>{
            let mut writer=flate2::GzBuilder::new().mtime(0).write(Vec::new(),flate2::Compression::new(4));
            writer.write_all(data)?;writer.finish()
        },
        Encoding::Br=>{
            let mut out=Vec::new();
            {let mut writer=brotli::CompressorWriter::new(&mut out,4096,4,22);writer.write_all(data)?;}
            Ok(out)
        },
        Encoding::Identity=>Err(bad()),
    }
}
struct Representation{
    encoding:Encoding,
    variant:Option<(File,Metadata)>,
    compression:Option<OwnedSemaphorePermit>,
}
fn choose(root:&File,path:&str,source:&Metadata,req:&Request,policy:Policy,mime:&str)->io::Result<Option<Representation>>{
    let identity=||Representation{encoding:Encoding::Identity,variant:None,compression:None};
    // Prefer identity for GET ranges when acceptable; encoded ranges are
    // deliberately unsupported. HEAD has the same negotiation as plain GET.
    if (!req.head&&req.range_present&&req.encodings.identity>0)||!compressible(mime){
        return Ok((req.encodings.identity>0).then(identity))
    }
    let mut choices=[Encoding::Br,Encoding::Gzip,Encoding::Identity];
    choices.sort_by_key(|e|std::cmp::Reverse(req.encodings.quality(*e)));
    for encoding in choices{
        if req.encodings.quality(encoding)==0{continue}
        if encoding==Encoding::Identity{return Ok(Some(identity()))}
        if policy.precompressed{
            // Sidecars are internal confined regular-file opens next to an
            // already authorized original; never independently route suffixes.
            let candidate=format!("{path}{}",encoding.suffix());
            if let Ok(file)=routing::open_regular(root,&candidate){
                let m=file.metadata()?;
                if m.len()>0&&m.len()<=policy.max_bytes()&&
                    (m.mtime(),m.mtime_nsec())>=(source.mtime(),source.mtime_nsec())&&
                    m.modified().is_ok_and(|t|t<=SystemTime::now()){
                    return Ok(Some(Representation{encoding,variant:Some((file,m)),compression:None}))
                }
            }
        }
        if (COMPRESS_MIN..=COMPRESS_MAX).contains(&source.len()){
            if let Ok(slot)=COMPRESS_ADMISSION.get_or_init(||Arc::new(Semaphore::new(COMPRESS_SLOTS))).clone().try_acquire_owned(){
                return Ok(Some(Representation{encoding,variant:None,compression:Some(slot)}))
            }
        }
    }
    Ok(None)
}
struct StreamState{
    file:File,meta:Metadata,offset:u64,remaining:u64,permit:Arc<OwnedSemaphorePermit>,deadline:Instant,
}
// No producer or unbounded channel. Hyper demand drives one bounded blocking
// read at a time. Retain admission with each Bytes owner even after stream EOF
// or disconnect; an in-flight blocking syscall retains its own state.
fn stream_file(file:File,meta:Metadata,start:u64,count:u64,permit:Arc<OwnedSemaphorePermit>,timeout:u32)->Body{
    let state=StreamState{file,meta,offset:start,remaining:count,permit,deadline:Instant::now()+Duration::from_secs(u64::from(timeout))};
    let stream=futures_util::stream::unfold(Some(state),|state|async move{
        let mut state=state?;
        if state.remaining==0{return None}
        let left=state.deadline.saturating_duration_since(Instant::now());
        if left.is_zero(){return Some((Err(io::Error::new(io::ErrorKind::TimedOut,"static transfer deadline")),None))}
        let read=tokio::task::spawn_blocking(move||->io::Result<(Bytes,StreamState)>{
            let count=state.remaining.min(CHUNK as u64) as usize;
            let data=read_exact(&state.file,&state.meta,state.offset,count)?;
            state.offset+=count as u64;state.remaining-=count as u64;
            let chunk=Bytes::from_owner(crate::AdmittedBytes{data,_permit:state.permit.clone()});
            Ok((chunk,state))
        });
        match tokio::time::timeout(left,read).await{
            Ok(Ok(Ok((bytes,state))))=>Some((Ok(bytes),(state.remaining>0).then_some(state))),
            Ok(Ok(Err(e)))=>Some((Err(e),None)),
            Ok(Err(_))=>Some((Err(io::Error::other("static reader failed")),None)),
            Err(_)=>Some((Err(io::Error::new(io::ErrorKind::TimedOut,"static transfer deadline")),None)),
        }
    });
    Body::from_stream(stream)
}
pub fn serve(root:&File,path:&str,mime:&str,req:Request,policy:Policy,permit:OwnedSemaphorePermit)->io::Result<Reply>{
    let file=routing::open_regular(root,path)?;
    let source=file.metadata()?;
    if source.len()>policy.max_bytes(){return Err(bad())}
    if !req.allowed{
        return Ok(Response::builder().status(StatusCode::METHOD_NOT_ALLOWED).header(header::ALLOW,"GET, HEAD").body(Body::empty()).unwrap())
    }
    let vary=policy.gzip||policy.brotli;
    let Some(Representation{encoding,variant,compression})=choose(root,path,&source,&req,policy,mime)?else{
        return Ok(Response::builder().status(StatusCode::NOT_ACCEPTABLE)
            .header(header::VARY,"Accept-Encoding").header(header::CACHE_CONTROL,"no-store").body(Body::empty()).unwrap())
    };
    let tag=etag(&source,encoding,variant.as_ref().map(|(_,m)|m));
    let now=seconds(SystemTime::now()).ok_or_else(bad)?;
    let modified=source.modified().ok().and_then(seconds).filter(|m|*m<=now);
    let modified=match variant.as_ref(){
        Some((_,m))=>modified.zip(m.modified().ok().and_then(seconds).filter(|m|*m<=now)).map(|(a,b)|a.max(b)),
        None=>modified,
    };
    let age=if mime.starts_with("text/html"){0}else{policy.cache_max_age};
    let cache=if age==0{"no-cache".to_owned()}else{format!("max-age={age}")};
    let mut res=Response::builder().header(header::CONTENT_TYPE,mime)
        .header(header::X_CONTENT_TYPE_OPTIONS,"nosniff")
        .header(header::ACCEPT_RANGES,if encoding==Encoding::Identity{"bytes"}else{"none"})
        .header(header::ETAG,tag.as_str()).header(header::CACHE_CONTROL,cache)
        .header(header::EXPIRES,httpdate::fmt_http_date(now+Duration::from_secs(age.into())));
    // Always vary if negotiation is possible, including identity and 304.
    // Even a disabled site can return 406 for explicit identity exclusion.
    if vary||req.encodings.identity==0{res=res.header(header::VARY,"Accept-Encoding")}
    if encoding!=Encoding::Identity{res=res.header(header::CONTENT_ENCODING,encoding.name())}
    if let Some(m)=modified{res=res.header(header::LAST_MODIFIED,httpdate::fmt_http_date(m))}
    if !same(&source,&file.metadata()?){return Err(bad())}
    if let Some((v,m))=&variant{if !same(m,&v.metadata()?){return Err(bad())}}
    let not_modified=if req.if_none_match_present{req.if_none_match.as_deref().is_some_and(|s|weak_match(s,&tag))}
        else{req.if_modified_since.as_deref().and_then(|s|httpdate::parse_http_date(s).ok()).zip(modified).is_some_and(|(since,m)|m<=since)};
    if not_modified{
        return Ok(res.status(StatusCode::NOT_MODIFIED).body(Body::empty()).unwrap())
    }
    let permit=Arc::new(permit);
    if let Some(_slot)=compression{
        // Static compression only; bounded input and concurrent encoders.
        // HEAD performs the same encoding to produce an accurate length.
        let input=read_exact(&file,&source,0,source.len() as usize)?;
        let data=compress(&input,encoding)?;
        let len=data.len();
        return Ok(res.header(header::CONTENT_LENGTH,len.to_string())
            .body(if req.head{Body::empty()}else{admitted_body(data,permit)}).unwrap())
    }
    let (file,meta)=variant.unwrap_or((file,source));
    let len=meta.len();
    // HEAD ignores Range. Weak ETags cannot satisfy If-Range. Conservatively
    // accept a date only if exact and at least 60s older than response time.
    let range_allowed=encoding==Encoding::Identity&&!req.head&&(!req.if_range_present||req.if_range.as_deref().and_then(|s|httpdate::parse_http_date(s).ok())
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
    let body=if req.head||count==0{Body::empty()}
        else if count<=CHUNK as u64{admitted_body(read_exact(&file,&meta,start,count as usize)?,permit)}
        else{stream_file(file,meta,start,count,permit,policy.stream_timeout_seconds)};
    Ok(res.header(header::CONTENT_LENGTH,count.to_string()).body(body).unwrap())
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
    #[test]fn encoding_quality(){
        assert_eq!(qvalue("0.3"),Some(300));assert_eq!(qvalue("0.025"),Some(25));
        assert_eq!(qvalue("1.000"),Some(1000));assert_eq!(qvalue("1.001"),None);
        assert_eq!(qvalue("0.1234"),None);
        let mut h=HeaderMap::new();let policy=Policy{gzip:true,brotli:true,..Policy::default()};
        h.insert(header::ACCEPT_ENCODING,"gzip;q=0.5, br;q=0.8, identity;q=0".parse().unwrap());
        let e=Encodings::parse(&h,policy);
        assert_eq!((e.gzip,e.br,e.identity),(500,800,0));
        h.insert(header::ACCEPT_ENCODING,"*;q=0, gzip".parse().unwrap());
        let e=Encodings::parse(&h,policy);
        assert_eq!((e.gzip,e.br,e.identity),(1000,0,0));
        h.insert(header::ACCEPT_ENCODING,"br;q=1, br;q=0".parse().unwrap());
        let e=Encodings::parse(&h,policy);
        assert_eq!((e.gzip,e.br,e.identity),(0,0,1000));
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
