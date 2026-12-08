//! Dedicated bounded HTTP-01 responder. Never routes to PHP or the web root.
use serde::Deserialize;
use std::{collections::HashMap,fs::{self,OpenOptions},io::{self,Read},net::SocketAddr,os::unix::fs::{MetadataExt,OpenOptionsExt},path::{Path,PathBuf},sync::Arc,time::Duration};
use tokio::{io::{AsyncReadExt,AsyncWriteExt},net::{TcpListener,TcpStream},sync::Semaphore,time::timeout};
type Result<T>=std::result::Result<T,Box<dyn std::error::Error>>;
const PREFIX:&str="/.well-known/acme-challenge/";
const MAX_HEADER:usize=8192;
const MAX_TOKEN:usize=256;
const MAX_BODY:usize=512;
const DEADLINE:Duration=Duration::from_secs(3);
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Config{listen:SocketAddr,hosts:HashMap<String,PathBuf>}
fn bad(msg:&'static str)->io::Error{io::Error::new(io::ErrorKind::InvalidData,msg)}
fn protected(path:&Path,dir:bool)->io::Result<()>{
    if !path.is_absolute()||fs::canonicalize(path)?!=path{return Err(bad("ACME path must be canonical absolute"))}
    for (i,p) in path.ancestors().enumerate(){
        let m=fs::symlink_metadata(p)?;
        if m.uid()!=0||m.mode()&0o022!=0||m.file_type().is_symlink()||
            (if i==0&&!dir{!m.is_file()}else{!m.is_dir()}){
            return Err(bad("ACME paths must be protected by administrator ownership"))
        }
    }
    Ok(())
}
fn token(s:&str)->bool{
    (22..=MAX_TOKEN).contains(&s.len())&&s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'-'|b'_'))
}
// Parse exactly one bodyless origin-form GET. No decoding, redirects,
// proxy headers, generic file service or application fallback.
fn request(data:&[u8])->io::Result<(String,&str)>{
    let text=std::str::from_utf8(data).map_err(|_|bad("invalid header"))?;
    let (head,tail)=text.split_once("\r\n\r\n").ok_or_else(||bad("incomplete header"))?;
    if !tail.is_empty(){return Err(bad("unexpected request body or pipeline"))}
    let mut lines=head.split("\r\n");
    let first=lines.next().ok_or_else(||bad("missing request line"))?;
    let mut parts=first.split(' ');
    if parts.next()!=Some("GET"){return Err(bad("GET required"))}
    let target=parts.next().ok_or_else(||bad("missing target"))?;
    if !matches!(parts.next(),Some("HTTP/1.1"|"HTTP/1.0"))||parts.next().is_some(){return Err(bad("invalid HTTP version"))}
    let t=target.strip_prefix(PREFIX).filter(|s|token(s)).ok_or_else(||bad("invalid challenge token"))?;
    let mut host=None;let mut length=false;
    for line in lines{
        let (k,v)=line.split_once(':').ok_or_else(||bad("invalid header field"))?;
        let name=axum::http::HeaderName::from_bytes(k.as_bytes()).map_err(|_|bad("invalid header name"))?;
        if v.bytes().any(|b|b<32&&b!=9||b==127){return Err(bad("invalid header value"))}
        let v=v.trim_matches([' ','\t']);
        if name==axum::http::header::HOST{
            if host.is_some(){return Err(bad("duplicate Host"))}
            let a=v.parse::<axum::http::uri::Authority>().map_err(|_|bad("invalid Host"))?;
            if !crate::handoff::valid_host(a.host()){return Err(bad("invalid host name"))}
            host=Some(a.host().to_ascii_lowercase());
        }else if name==axum::http::header::TRANSFER_ENCODING||name==axum::http::header::EXPECT{
            return Err(bad("unsupported request framing"))
        }else if name==axum::http::header::CONTENT_LENGTH{
            if length||v!="0"{return Err(bad("body not allowed"))}length=true;
        }
    }
    Ok((host.ok_or_else(||bad("missing Host"))?,t))
}
fn read_token(dir:&Path,t:&str)->io::Result<Vec<u8>>{
    if !token(t){return Err(bad("invalid token"))}
    // Every ancestor was verified during startup. Only trusted root can
    // change the directories; recheck before opening to reject symlinks.
    protected(dir,true)?;
    let file=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(dir.join(t))?;
    let m=file.metadata()?;
    if !m.is_file()||m.uid()!=0||m.mode()&0o022!=0||m.nlink()!=1||m.len()>MAX_BODY as u64{return Err(bad("invalid challenge file"))}
    let mut data=Vec::new();file.take((MAX_BODY+1) as u64).read_to_end(&mut data)?;
    let text=std::str::from_utf8(&data).map_err(|_|bad("invalid key authorization"))?;
    let (prefix,thumbprint)=text.split_once('.').ok_or_else(||bad("invalid key authorization"))?;
    if data.len()>MAX_BODY||prefix!=t||thumbprint.len()!=43||!token(thumbprint){return Err(bad("invalid key authorization"))}
    Ok(data)
}
async fn handle(mut stream:TcpStream,hosts:Arc<HashMap<String,PathBuf>>)->io::Result<()>{
    let mut buf=[0u8;MAX_HEADER];let mut n=0;
    loop{
        if n==buf.len(){return Err(bad("header too large"))}
        let got=stream.read(&mut buf[n..]).await?;
        if got==0{return Ok(())}n+=got;
        if buf[..n].windows(4).any(|x|x==b"\r\n\r\n"){break}
    }
    let (status,body)=match request(&buf[..n]){
        Ok((host,t))=>{
            match hosts.get(&host).and_then(|dir|read_token(dir,t).ok()){
                Some(body)=>("200 OK",body),
                None=>("404 Not Found",Vec::new())
            }
        },
        Err(_)=>("400 Bad Request",Vec::new())
    };
    let head=format!("HTTP/1.1 {status}\r\nContent-Type: application/octet-stream\r\nContent-Length: {}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n",body.len());
    stream.write_all(head.as_bytes()).await?;stream.write_all(&body).await?;stream.shutdown().await
}
pub fn run(args:&[String])->Result<()>{
    if args.len()!=1{return Err("usage: sakerphp tls challenge-serve CONFIG_TOML".into())}
    if unsafe{libc::geteuid()}==0{return Err("ACME HTTP-01 responder must run as non-root".into())}
    let path=Path::new(&args[0]);protected(path,false)?;
    let file=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path)?;
    let mut text=String::new();file.take(65537).read_to_string(&mut text)?;
    if text.len()>65536{return Err("ACME config too large".into())}
    let cfg:Config=toml::from_str(&text)?;
    if !cfg.listen.ip().is_loopback()||cfg.listen.port()<1024||cfg.hosts.is_empty()||cfg.hosts.len()>256{
        return Err("ACME responder requires loopback high port and 1..256 hosts".into())
    }
    let mut hosts=HashMap::new();
    for (host,webroot) in cfg.hosts{
        if !crate::handoff::valid_host(&host){return Err("invalid ACME host".into())}
        protected(&webroot,true)?;
        let dir=webroot.join(".well-known/acme-challenge");protected(&dir,true)?;
        if hosts.insert(host.to_ascii_lowercase(),dir).is_some(){return Err("duplicate ACME host".into())}
    }
    let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build()?;
    rt.block_on(async move{
        let listener=TcpListener::bind(cfg.listen).await?;
        let hosts=Arc::new(hosts);let slots=Arc::new(Semaphore::new(64));
        let mut term=tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
        println!("SAKER_ACME_HTTP01_READY {}",cfg.listen);
        loop{
            tokio::select!{
                _=term.recv()=>break,
                accepted=listener.accept()=>{
                    let (stream,_)=accepted?;
                    let Ok(permit)=slots.clone().try_acquire_owned()else{continue};
                    let hosts=hosts.clone();
                    tokio::spawn(async move{let _permit=permit;let _=timeout(DEADLINE,handle(stream,hosts)).await;});
                }
            }
        }
        Ok::<(),io::Error>(())
    })?;
    Ok(())
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn strict_origin_request(){
        let t="abcdefghijklmnopqrstuvwxyz0123456789";
        let valid=format!("GET {PREFIX}{t} HTTP/1.1\r\nHost: A.test:80\r\n\r\n");
        assert_eq!(request(valid.as_bytes()).unwrap(),("a.test".into(),t));
        for invalid in [
            valid.replace("GET","POST"),valid.replace(t,"../secret"),valid.replace(t,"a%2fb"),
            valid.replace(t,&format!("{t}?q=1")),valid.replace("Host: A.test:80","Host: a.test\r\nHost: b.test"),
            valid.replace("Host: A.test:80","Host: a.test\r\nTransfer-Encoding: chunked"),
            valid.replace("Host: A.test:80","Host: a.test\r\nContent-Length: 1"),format!("{valid}x")
        ]{assert!(request(invalid.as_bytes()).is_err(),"{invalid}");}
    }
}
