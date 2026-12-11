//! TLS-only ghost links, with local or site-master registry.
//! Cookie proof is independent of the application's JWT/session implementation.
use crate::{download_client,download_wire,download_registry::{Binding,Options,Lease,Error},private_delivery::{Policy,reject,attachment},routing,static_http,Reply};
use axum::{body::{Body,Bytes},http::{header,HeaderMap,HeaderValue,Method,StatusCode,Response}};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD,Engine};
use http_body::{Body as HttpBody,Frame,SizeHint};
use std::{fs::{File,Metadata},io::Write,net::IpAddr,os::{fd::{AsRawFd,FromRawFd},unix::fs::MetadataExt},pin::Pin,sync::{Arc,OnceLock},task::{Context,Poll},time::{Duration,Instant}};
pub const PREFIX:&str="/_server/download/";
const COOKIE:&str="__Secure-server-download";
static SITE:OnceLock<Arc<Policy>>=OnceLock::new();
static AUDIT:OnceLock<std::sync::Weak<crate::telemetry::Log>>=OnceLock::new();
pub fn install_audit(log:Arc<crate::telemetry::Log>){let _=AUDIT.set(Arc::downgrade(&log));}
pub(crate) fn audit(event:&'static str){if let Some(log)=AUDIT.get().and_then(|w|w.upgrade()){log.runtime(event,None)}}
pub fn install(policy:Arc<Policy>)->Result<(),&'static str>{SITE.set(policy).map_err(|_|"ghost policy already installed")}
pub fn reserved(path:&str)->bool{path=="/_server/download"||path.starts_with(PREFIX)}
pub struct GhostFile{root:Arc<File>,path:String,file:File,meta:Metadata,_storage:Option<tokio::sync::OwnedSemaphorePermit>}
fn same(a:&Metadata,b:&Metadata)->bool{
    a.dev()==b.dev()&&a.ino()==b.ino()&&a.len()==b.len()&&a.mtime()==b.mtime()&&a.mtime_nsec()==b.mtime_nsec()&&
    a.ctime()==b.ctime()&&a.ctime_nsec()==b.ctime_nsec()&&a.nlink()==b.nlink()
}
fn proof(headers:&HeaderMap)->Result<Option<String>,()>{
    let mut found=None;
    for value in headers.get_all(header::COOKIE).iter(){
        let s=value.to_str().map_err(|_|())?;
        for part in s.split(';'){
            let Some((name,value))=part.trim().split_once('=')else{continue};
            if name==COOKIE{
                if found.is_some()||value.len()!=43||!value.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'-'||b==b'_'){return Err(())}
                found=Some(value.to_owned());
            }
        }
    }
    Ok(found)
}
impl Policy{
    fn issue(&self,target:&str,ttl:u32,count:u16,resume:bool,bind:bool,ip:Option<IpAddr>)->Result<(String,String),Error>{
        let (root,path)=self.resolve(target).ok_or(Error::Invalid)?;
        let file=routing::open_regular(&root,&path).map_err(|_|Error::Unavailable)?;
        let meta=file.metadata().map_err(|_|Error::Unavailable)?;
        let len=meta.len();
        if meta.nlink()!=1||len>u64::from(self.static_policy.max_file_mib)*1024*1024{return Err(Error::Invalid)}
        self.issue_file(GhostFile{root,path,file,meta,_storage:None},ttl,count,resume,bind,ip)
    }
    fn issue_data(&self,data:&[u8],filename:&str,ttl:u32,count:u16,resume:bool,bind:bool,ip:Option<IpAddr>)->Result<(String,String),Error>{
        if filename.is_empty()||filename.len()>255||filename.starts_with('.')||
            !filename.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'_'|b'-'|b'.'))||
            data.len()>64*1024*1024||data.len() as u64>u64::from(self.static_policy.max_file_mib)*1024*1024{return Err(Error::Invalid)}
        if self.ghosts.is_none(){return Err(Error::Unavailable)}
        let units=(data.len().div_ceil(1024).max(1)) as u32;
        let memory=data.len()<=1024*1024;
        let (root,quota)=if memory{
            (self.roots.values().next().ok_or(Error::Unavailable)?.clone(),self.dynamic_memory.clone())
        }else{
            (self.dynamic_spool.as_ref().ok_or(Error::Unavailable)?.clone(),self.dynamic_disk.clone())
        };
        let permit=quota.try_acquire_many_owned(units).map_err(|_|Error::Capacity)?;
        // Anonymous storage: final descriptor closes on consumption, expiry,
        // revocation or crash. Never fall back to a named file.
        let fd=unsafe{if memory{
            libc::memfd_create(c"server-download".as_ptr(),libc::MFD_CLOEXEC|libc::MFD_ALLOW_SEALING)
        }else{
            libc::openat(root.as_raw_fd(),c".".as_ptr(),libc::O_TMPFILE|libc::O_RDWR|libc::O_CLOEXEC|libc::O_EXCL,0o600 as libc::mode_t)
        }};
        if fd<0{return Err(Error::Unavailable)}
        let mut file=unsafe{File::from_raw_fd(fd)};
        file.write_all(data).map_err(|_|Error::Unavailable)?;
        if memory&&unsafe{libc::fcntl(file.as_raw_fd(),libc::F_ADD_SEALS,
            libc::F_SEAL_WRITE|libc::F_SEAL_GROW|libc::F_SEAL_SHRINK|libc::F_SEAL_SEAL)}<0{return Err(Error::Unavailable)}
        let meta=file.metadata().map_err(|_|Error::Unavailable)?;
        if meta.nlink()!=0||meta.len()!=data.len() as u64{return Err(Error::Unavailable)}
        self.issue_file(GhostFile{root,path:format!("/{filename}"),file,meta,_storage:Some(permit)},ttl,count,resume,bind,ip)
    }
    fn issue_file(&self,value:GhostFile,ttl:u32,count:u16,resume:bool,bind:bool,ip:Option<IpAddr>)->Result<(String,String),Error>{
        let registry=self.ghosts.as_ref().ok_or(Error::Unavailable)?;
        let len=value.meta.len();
        let cookie=if bind{
            let mut raw=[0u8;32];getrandom::getrandom(&mut raw).map_err(|_|Error::Entropy)?;
            URL_SAFE_NO_PAD.encode(raw)
        }else{String::new()};
        let token=if let Some(client)=download_client::get(){
            let filename=value.path.rsplit('/').next().ok_or(Error::Invalid)?.to_owned();
            client.issue(&value.file,filename,ttl,count,resume,download_wire::Proof{credential:bind.then(||cookie.clone()),ip})?
        }else{
            let binding=Binding::new(bind.then_some(cookie.as_bytes()),ip)?;
            registry.issue(value,len,Options{ttl:Duration::from_secs(ttl.into()),max_downloads:count,resume,binding},Instant::now())?
        };
        audit("download_issued");
        Ok((token,cookie))
    }
    pub async fn redeem(&self,path:&str,method:&Method,headers:&HeaderMap,ip:IpAddr)->Reply{
        let Some(registry)=self.ghosts.as_ref()else{return reject(StatusCode::NOT_FOUND)};
        let Some(token)=path.strip_prefix(PREFIX)else{return reject(StatusCode::NOT_FOUND)};
        if !matches!(*method,Method::GET|Method::HEAD){
            let mut r=reject(StatusCode::METHOD_NOT_ALLOWED);r.headers_mut().insert(header::ALLOW,HeaderValue::from_static("GET, HEAD"));return r
        }
        let Ok(cookie)=proof(headers)else{return reject(StatusCode::NOT_FOUND)};
        let Ok(binding)=Binding::new(cookie.as_deref().map(str::as_bytes),Some(ip))else{return reject(StatusCode::NOT_FOUND)};
        let Ok(permit)=self.slots.clone().try_acquire_owned()else{return reject(StatusCode::SERVICE_UNAVAILABLE)};
        let remote=download_client::get();
        let proof=download_wire::Proof{credential:cookie,ip:Some(ip)};
        let (value,len)=if let Some(client)=remote.clone(){
            let token=token.to_owned();let proof=proof.clone();
            let result=tokio::task::spawn_blocking(move||client.inspect(token,proof)).await;
            let Ok(Ok((file,info)))=result else{return reject(StatusCode::NOT_FOUND)};
            let Ok(meta)=file.metadata()else{return reject(StatusCode::NOT_FOUND)};
            if !meta.is_file()||meta.len()!=info.len||meta.dev()!=info.dev||meta.ino()!=info.ino||meta.mtime()!=info.mtime||meta.mtime_nsec()!=info.mtime_ns||meta.ctime()!=info.ctime||meta.ctime_nsec()!=info.ctime_ns||meta.nlink()!=info.links||info.len>u64::from(self.static_policy.max_file_mib)*1024*1024{return reject(StatusCode::NOT_FOUND)}
            let Some(root)=self.roots.values().next().cloned()else{return reject(StatusCode::NOT_FOUND)};
            (Arc::new(GhostFile{root,path:format!("/{}",info.filename),file,meta,_storage:None}),info.len)
        }else{
            let Ok(v)=registry.inspect(token,&binding,Instant::now())else{return reject(StatusCode::NOT_FOUND)};v
        };
        let head=*method==Method::HEAD;
        let mut clean=HeaderMap::new();
        // Ghost links never use conditional cache validators. Single byte ranges only.
        for name in [header::RANGE,header::ACCEPT_ENCODING]{
            for v in headers.get_all(&name).iter(){clean.append(name.clone(),v.clone());}
        }
        let policy=self.static_policy.clone();
        let request=static_http::Request::from_headers(&clean,head,true,&policy);
        let filename=value.path.rsplit('/').next().unwrap_or("download").to_owned();
        let response=tokio::task::spawn_blocking(move||{
            let file=value.file.try_clone()?;
            if !same(&value.meta,&file.metadata()?){return Err(std::io::Error::other("ghost file changed"))}
            let check=file.try_clone()?;
            let response=static_http::serve_open(&value.root,&value.path,"application/octet-stream",request,&policy,permit,file)?;
            if !same(&value.meta,&check.metadata()?){return Err(std::io::Error::other("ghost file changed"))}
            Ok::<_,std::io::Error>(response)
        }).await;
        let Ok(Ok(mut r))=response else{return reject(StatusCode::NOT_FOUND)};
        let h=r.headers_mut();
        h.insert(header::CACHE_CONTROL,HeaderValue::from_static("private, no-store"));
        h.insert(header::CONTENT_DISPOSITION,attachment(&filename));
        h.insert(header::REFERRER_POLICY,HeaderValue::from_static("no-referrer"));
        for n in [header::EXPIRES,header::ETAG,header::LAST_MODIFIED]{h.remove(n);}
        if head||!matches!(r.status(),StatusCode::OK|StatusCode::PARTIAL_CONTENT){return r}
        let selected=if r.status()==StatusCode::OK{Some((0,len))}
            else{r.headers().get(header::CONTENT_RANGE).and_then(|v|v.to_str().ok()).and_then(|v|{
                let (range,total)=v.strip_prefix("bytes ")?.split_once('/')?;
                if total.parse::<u64>().ok()?!=len{return None}
                let (a,b)=range.split_once('-')?;
                Some((a.parse::<u64>().ok()?,b.parse::<u64>().ok()?.checked_add(1)?))
            })};
        let Some((start,end))=selected else{return reject(StatusCode::BAD_GATEWAY)};
        if let Some(client)=remote{
            let token=token.to_owned();let result=tokio::task::spawn_blocking(move||client.acquire(token,proof,start,end)).await;
            let lease=match result{
                Ok(Ok(l))=>l,
                Ok(Err(Error::Busy))=>return reject(StatusCode::CONFLICT),
                Ok(Err(Error::Invalid))=>return reject(StatusCode::RANGE_NOT_SATISFIABLE),
                _=>return reject(StatusCode::NOT_FOUND)
            };
            if start==end{
                if !tokio::task::spawn_blocking(move||lease.finish(0)).await.is_ok_and(|r|r.is_ok()){return reject(StatusCode::NOT_FOUND)}
                return r
            }
            let (parts,body)=r.into_parts();
            return Response::from_parts(parts,download_client::tracked(body,lease,end-start))
        }
        let lease=match registry.acquire(token,&binding,start,end,Instant::now()){
            Ok(v)=>v,
            Err(Error::Busy)=>return reject(StatusCode::CONFLICT),
            Err(Error::Invalid)=>return reject(StatusCode::RANGE_NOT_SATISFIABLE),
            _=>return reject(StatusCode::NOT_FOUND)
        };
        if start==end{if lease.finish(0,Instant::now()).is_err(){return reject(StatusCode::NOT_FOUND)}return r}
        let (parts,body)=r.into_parts();
        Response::from_parts(parts,Body::new(Tracked{inner:body,lease:Some(lease),emitted:0,expected:end-start}))
    }
}
struct Tracked{inner:Body,lease:Option<Lease<GhostFile>>,emitted:u64,expected:u64}
impl Tracked{
    fn finish(&mut self)->bool{
        if let Some(lease)=self.lease.take(){
            let result=lease.finish(self.emitted,Instant::now());
            if result==Ok(true){audit("download_consumed");}
            return result.is_ok()
        }
        false
    }
}
impl Drop for Tracked{fn drop(&mut self){if self.emitted>0{let _=self.finish();}}}
impl HttpBody for Tracked{
    type Data=Bytes;type Error=axum::Error;
    fn poll_frame(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<Option<Result<Frame<Bytes>,Self::Error>>>{
        let this=self.get_mut();
        if let Some(lease)=this.lease.as_ref(){
            if !lease.live(Instant::now()){
                this.lease.take();return Poll::Ready(Some(Err(axum::Error::new(std::io::Error::other("download unavailable")))))
            }
        }else{return Poll::Ready(None)}
        let result=Pin::new(&mut this.inner).poll_frame(cx);
        match &result{
            Poll::Ready(Some(Ok(frame)))=>{
                if !this.lease.as_ref().is_some_and(|l|l.live(Instant::now())){
                    this.lease.take();return Poll::Ready(Some(Err(axum::Error::new(std::io::Error::other("download unavailable")))))
                }
                if let Some(data)=frame.data_ref(){
                    this.emitted=this.emitted.saturating_add(data.len() as u64);
                    if this.emitted>this.expected{
                        this.lease.take();return Poll::Ready(Some(Err(axum::Error::new(std::io::Error::other("download length mismatch")))))
                    }
                }
                if this.emitted==this.expected&&!this.finish(){return Poll::Ready(Some(Err(axum::Error::new(std::io::Error::other("download unavailable")))))}
            },
            Poll::Ready(Some(Err(_)))|Poll::Ready(None)=>{let _=this.finish();},
            Poll::Pending=>{}
        }
        result
    }
    fn is_end_stream(&self)->bool{self.lease.is_none()}
    fn size_hint(&self)->SizeHint{self.inner.size_hint()}
}
// The C bridge owns and validates the buffers; output is two fixed ASCII
// fields (43-byte token and 43-byte proof, zero proof for explicitly unbound).
#[no_mangle]
pub extern "C" fn pr_download_issue(path:*const u8,len:usize,ttl:u32,count:u32,resume:i32,bind:i32,ip:*const u8,ip_len:usize,out:*mut u8)->i32{
    if path.is_null()||out.is_null()||len==0||len>4161||count>100||ttl==0||ttl>86400||ip_len>64||(ip_len>0&&ip.is_null()){return 0}
    std::panic::catch_unwind(||{
        let Some(policy)=SITE.get()else{return 0};
        let Ok(path)=std::str::from_utf8(unsafe{std::slice::from_raw_parts(path,len)})else{return 0};
        let ip=if ip_len==0{None}else{
            let Ok(ip)=std::str::from_utf8(unsafe{std::slice::from_raw_parts(ip,ip_len)})else{return 0};
            let Ok(ip)=ip.parse::<IpAddr>()else{return 0};Some(ip)
        };
        let Ok((token,cookie))=policy.issue(path,ttl,count as u16,resume!=0,bind!=0,ip)else{return 0};
        unsafe{std::ptr::write_bytes(out,0,86);std::ptr::copy_nonoverlapping(token.as_ptr(),out,43);
            if !cookie.is_empty(){std::ptr::copy_nonoverlapping(cookie.as_ptr(),out.add(43),43);}}
        1
    }).unwrap_or(0)
}
#[no_mangle]
pub extern "C" fn pr_download_issue_data(data:*const u8,len:usize,name:*const u8,name_len:usize,ttl:u32,count:u32,resume:i32,bind:i32,ip:*const u8,ip_len:usize,out:*mut u8)->i32{
    if data.is_null()||name.is_null()||out.is_null()||len>64*1024*1024||name_len==0||name_len>255||count>100||ttl==0||ttl>86400||ip_len>64||(ip_len>0&&ip.is_null()){return 0}
    std::panic::catch_unwind(||{
        let Some(policy)=SITE.get()else{return 0};
        let Ok(name)=std::str::from_utf8(unsafe{std::slice::from_raw_parts(name,name_len)})else{return 0};
        let data=unsafe{std::slice::from_raw_parts(data,len)};
        let ip=if ip_len==0{None}else{
            let Ok(ip)=std::str::from_utf8(unsafe{std::slice::from_raw_parts(ip,ip_len)})else{return 0};
            let Ok(ip)=ip.parse::<IpAddr>()else{return 0};Some(ip)
        };
        let Ok((token,cookie))=policy.issue_data(data,name,ttl,count as u16,resume!=0,bind!=0,ip)else{return 0};
        unsafe{std::ptr::write_bytes(out,0,86);std::ptr::copy_nonoverlapping(token.as_ptr(),out,43);
            if !cookie.is_empty(){std::ptr::copy_nonoverlapping(cookie.as_ptr(),out.add(43),43);}}
        1
    }).unwrap_or(0)
}
#[no_mangle]
pub extern "C" fn pr_download_revoke(token:*const u8,len:usize)->i32{
    if token.is_null()||len!=43{return 0}
    std::panic::catch_unwind(||{
        let Ok(token)=std::str::from_utf8(unsafe{std::slice::from_raw_parts(token,len)})else{return 0};
        let revoked=if let Some(client)=download_client::get(){client.revoke(token.to_owned()).unwrap_or(false)}
        else{SITE.get().and_then(|p|p.ghosts.as_ref()).is_some_and(|r|r.revoke(token))};
        if revoked{audit("download_revoked");}i32::from(revoked)
    }).unwrap_or(0)
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn reserved_and_proof(){
        assert!(reserved("/_server/download/a"));assert!(!reserved("/_server/downloaded"));
        let mut h=HeaderMap::new();h.insert(header::COOKIE,HeaderValue::from_static("a=b; __Secure-server-download=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"));
        assert_eq!(proof(&h).unwrap().unwrap().len(),43);
        h.append(header::COOKIE,HeaderValue::from_static("__Secure-server-download=BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"));
        assert!(proof(&h).is_err());
    }
}
