//! Administrative renewal policy; no code on the serving path.
use serde::{Deserialize,Serialize};
use sha2::{Digest,Sha256};
use std::{io,path::Path};
use x509_parser::prelude::*;
use instant_acme::CertificateIdentifier;
type Result<T>=std::result::Result<T,Box<dyn std::error::Error>>;
#[derive(Clone,Copy,Debug,Deserialize,PartialEq,Eq)]
#[serde(rename_all="lowercase")]
pub(crate) enum Strategy{Ari,Percent}
#[derive(Clone,Copy,Debug,Deserialize,Default)]
#[serde(default,deny_unknown_fields)]
pub(crate) struct Policy{
    pub enabled:Option<bool>,
    pub strategy:Option<Strategy>,
    pub percent:Option<u8>,
}
#[derive(Clone,Copy,Debug)]
pub(crate) struct Effective{pub enabled:bool,pub strategy:Strategy,pub percent:u8}
impl Policy{
    pub fn effective(self,site:Self)->Result<Effective>{
        for pct in [self.percent,site.percent].into_iter().flatten(){
            if !(50..=90).contains(&pct){return Err("ACME renewal percent must be 50..90 elapsed".into())}
        }
        Ok(Effective{enabled:self.enabled.unwrap_or(true)&&site.enabled.unwrap_or(true),
            strategy:site.strategy.or(self.strategy).unwrap_or(Strategy::Ari),
            percent:site.percent.or(self.percent).unwrap_or(67)})
    }
}
pub(crate) struct Leaf{pub start:i64,pub end:i64,pub digest:String,pub id:Option<CertificateIdentifier<'static>>}
pub(crate) fn leaf_bytes(bytes:&[u8])->Result<Leaf>{
    if bytes.is_empty()||bytes.len()>1024*1024{return Err("invalid ACME certificate size".into())}
    let (_,pem)=x509_parser::pem::parse_x509_pem(bytes).map_err(|_|"invalid ACME leaf PEM")?;
    if pem.label!="CERTIFICATE"{return Err("expected ACME leaf certificate".into())}
    let (rest,cert)=X509Certificate::from_der(&pem.contents).map_err(|_|"invalid ACME leaf DER")?;
    if !rest.is_empty(){return Err("trailing ACME leaf DER".into())}
    let start=cert.validity().not_before.timestamp();let end=cert.validity().not_after.timestamp();
    if end<=start{return Err("invalid ACME certificate lifetime".into())}
    let der=rustls::pki_types::CertificateDer::from(pem.contents.as_slice());
    let id=CertificateIdentifier::try_from(&der).ok().map(|x|x.into_owned());
    Ok(Leaf{start,end,digest:format!("{:x}",Sha256::digest(&pem.contents)),id})
}
pub(crate) fn leaf(path:&Path)->Result<Leaf>{
    let m=std::fs::metadata(path)?;
    if !m.is_file()||m.len()>1024*1024{return Err("invalid ACME certificate file".into())}
    leaf_bytes(&std::fs::read(path)?)
}
pub(crate) fn now()->Result<i64>{
    Ok(i64::try_from(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_secs())?)
}
fn lifetime(start:i64,end:i64)->Result<i64>{
    let life=end.checked_sub(start).ok_or("invalid certificate interval")?;
    if life<=0||life>100*366*86400{return Err("invalid certificate interval".into())}
    Ok(life)
}
// Up to 24h safety margin for ordinary certificates; scale for short lifetimes.
pub(crate) fn latest(start:i64,end:i64)->Result<i64>{
    let life=lifetime(start,end)?;
    Ok(end-(life/10).clamp(1,86400))
}
pub(crate) fn fractional(start:i64,end:i64,pct:u8)->Result<i64>{
    if !(50..=90).contains(&pct){return Err("invalid renewal percent".into())}
    let life=lifetime(start,end)?;
    Ok((start+life*i64::from(pct)/100).min(latest(start,end)?))
}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct AriSchedule{pub start:i64,pub end:i64,pub target:i64,pub refresh:i64}
pub(crate) fn ari_target(start:i64,end:i64,now:i64,latest:i64,entropy:u64,old:Option<&AriSchedule>)->Result<i64>{
    if end<=start{return Err("invalid ARI window".into())}
    if let Some(s)=old{if s.start==start&&s.end==end&&s.target>=start&&s.target<end{return Ok(s.target.min(latest))}}
    if start<=now{return Ok(now.min(latest))}
    let width=end.checked_sub(start).ok_or("invalid ARI interval")?;
    if width>366*86400{return Err("invalid ARI interval".into())}
    // Multiply-high uniformly maps a 64-bit random draw into the window.
    let offset=((u128::from(entropy)*width as u128)>>64) as i64;
    Ok((start+offset).min(latest))
}
pub(crate) fn entropy()->Result<u64>{
    let mut b=[0u8;8];getrandom::getrandom(&mut b).map_err(|_|io::Error::other("ACME scheduling randomness unavailable"))?;
    Ok(u64::from_le_bytes(b))
}
// Exponential retry interval: 1, 2, 4, 8, 16, 24 hours with up to
// 15 minutes jitter, capped at 24 hours. No aggressive near-expiry retries.
pub(crate) fn retry_delay(attempt:u32,entropy:u64)->i64{
    let base=3600i64*(1i64<<attempt.saturating_sub(1).min(5));
    (base+((u128::from(entropy)*900)>>64) as i64).min(86400)
}
pub(crate) fn expiry_alert(now:i64,end:i64)->Option<&'static str>{
    let remaining=end.saturating_sub(now);
    if remaining<=0{Some("expired")}else if remaining<=86400{Some("critical")}else if remaining<=7*86400{Some("warning")}else{None}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn retry_bounds_and_expiry_alerts(){
        for (attempt,hours) in [(1,1),(2,2),(3,4),(4,8),(5,16),(6,24),(100,24)]{
            assert_eq!(retry_delay(attempt,0),hours*3600);
            assert!(retry_delay(attempt,u64::MAX)<=86400);
        }
        assert_eq!(retry_delay(1,u64::MAX),4499);
        assert_eq!(expiry_alert(100,100),Some("expired"));
        assert_eq!(expiry_alert(0,86400),Some("critical"));
        assert_eq!(expiry_alert(0,7*86400),Some("warning"));
        assert_eq!(expiry_alert(0,7*86400+1),None);
    }
    #[test]fn validity_fraction_and_bounds(){
        for days in [45,64,90]{let life=days*86400;assert_eq!(fractional(0,life,67).unwrap(),life*67/100);assert_eq!(fractional(0,life,70).unwrap(),life*70/100);}
        assert!(fractional(0,0,67).is_err());assert!(fractional(0,100,99).is_err());
        assert_eq!(fractional(0,3600,90).unwrap(),3240);
    }
    #[test]fn inheritance_and_global_veto(){
        let global=Policy{enabled:Some(false),strategy:Some(Strategy::Percent),percent:Some(75)};
        let site=Policy{enabled:Some(true),strategy:None,percent:Some(70)};
        let p=global.effective(site).unwrap();assert!(!p.enabled);assert_eq!(p.strategy,Strategy::Percent);assert_eq!(p.percent,70);
        let p=Policy::default().effective(Policy::default()).unwrap();assert!(p.enabled);assert_eq!(p.strategy,Strategy::Ari);assert_eq!(p.percent,67);
    }
    #[test]fn ari_window_stable_and_bounded(){
        let old=AriSchedule{start:100,end:200,target:150,refresh:90};
        assert_eq!(ari_target(100,200,80,300,0,Some(&old)).unwrap(),150);
        assert_eq!(ari_target(100,200,160,300,0,None).unwrap(),160);
        assert_eq!(ari_target(100,200,80,120,u64::MAX,None).unwrap(),120);
        assert_eq!(ari_target(100,200,80,300,0,None).unwrap(),100);
        assert!(ari_target(200,100,80,300,0,None).is_err());
    }
}
