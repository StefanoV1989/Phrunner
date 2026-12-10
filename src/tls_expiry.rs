//! Optional leaf validity enforcement at TLS certificate selection, not
//! at HTTP request handling. Default retains normal rustls/browser behavior.
use axum_server::tls_rustls::RustlsConfig;
use rustls::{ServerConfig,server::{ClientHello,ResolvesServerCert,ProducesTickets,NoServerSessionStorage},sign::CertifiedKey};
use std::{io,path::Path,sync::Arc,time::{SystemTime,UNIX_EPOCH}};
use x509_parser::prelude::*;
fn bad(message:&str)->io::Error{io::Error::new(io::ErrorKind::InvalidData,message)}
#[derive(Debug)]
struct Validity{start:i64,end:i64,der:Vec<u8>}
impl Validity{
    fn parse(pem:&[u8])->io::Result<Self>{
        let (_,leaf)=x509_parser::pem::parse_x509_pem(pem).map_err(|_|bad("TLS validity guard: invalid leaf PEM"))?;
        if leaf.label!="CERTIFICATE"{return Err(bad("TLS validity guard: expected first certificate"))}
        let (rest,cert)=X509Certificate::from_der(&leaf.contents).map_err(|_|bad("TLS validity guard: invalid leaf DER"))?;
        if !rest.is_empty(){return Err(bad("TLS validity guard: trailing leaf DER"))}
        let start=cert.validity().not_before.timestamp();let end=cert.validity().not_after.timestamp();
        if end<=start{return Err(bad("TLS validity guard: invalid leaf interval"))}
        Ok(Self{start,end,der:leaf.contents})
    }
    fn permits(&self,now:i64)->bool{now>=self.start&&now<self.end}
    fn valid_now(&self)->bool{
        let now=SystemTime::now().duration_since(UNIX_EPOCH).ok().and_then(|d|i64::try_from(d.as_secs()).ok());
        now.is_some_and(|now|self.permits(now))
    }
}
#[derive(Debug)]
struct GuardedResolver{inner:Arc<dyn ResolvesServerCert>,validity:Validity}
impl ResolvesServerCert for GuardedResolver{
    fn resolve(&self,hello:ClientHello<'_>)->Option<Arc<CertifiedKey>>{
        if !self.validity.valid_now(){return None}
        let key=self.inner.resolve(hello)?;
        // Enforce the exact leaf actually selected by the TLS configuration,
        // not merely a different certificate parsed from the same PEM.
        if key.cert.first()?.as_ref()!=self.validity.der.as_slice(){return None}
        Some(key)
    }
}
#[derive(Debug)]
struct NoTickets;
impl ProducesTickets for NoTickets{
    fn enabled(&self)->bool{false}
    fn lifetime(&self)->u32{0}
    fn encrypt(&self,_:&[u8])->Option<Vec<u8>>{None}
    fn decrypt(&self,_:&[u8])->Option<Vec<u8>>{None}
}
fn guard(config:&mut ServerConfig,validity:Validity){
    config.cert_resolver=Arc::new(GuardedResolver{inner:config.cert_resolver.clone(),validity});
    // A resumed TLS session can omit certificate selection. Disable both
    // stateful and stateless resumption only in strict mode.
    config.session_storage=Arc::new(NoServerSessionStorage{});
    config.ticketer=Arc::new(NoTickets);
    config.send_tls13_tickets=0;
    config.max_early_data_size=0;
}
pub async fn load(cert:&Path,key:&Path,reject_expired:bool)->io::Result<RustlsConfig>{
    if !reject_expired{return RustlsConfig::from_pem_file(cert,key).await}
    // Read the same certificate bytes used by rustls, once per generation.
    let bytes=tokio::fs::read(cert).await?;
    let validity=Validity::parse(&bytes)?;
    let private=tokio::fs::read(key).await?;
    let loaded=RustlsConfig::from_pem(bytes,private).await?;
    let mut config=(*loaded.get_inner()).clone();
    guard(&mut config,validity);
    Ok(RustlsConfig::from_config(Arc::new(config)))
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn validity_boundary(){
        let v=Validity{start:100,end:200,der:Vec::new()};
        assert!(!v.permits(99));assert!(v.permits(100));assert!(v.permits(199));assert!(!v.permits(200));
        assert!(!v.permits(201));assert!(Validity::parse(b"invalid").is_err());
    }
}
