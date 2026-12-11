//! Private generation routing keys, shared only with the isolated worker.
//! CID = 96 random bits and 64-bit truncated keyed authenticator. No visible
//! host or generation prefix; route only among already validated peer owners.
use aws_lc_rs::{hmac,hkdf};
use quinn_proto::{ConnectionId,ConnectionIdGenerator,EndpointConfig,crypto::HandshakeTokenKey};
use std::{sync::Arc,time::Duration};
use subtle::ConstantTimeEq;
pub const CID_LEN:usize=20;
pub const BOOT_LEN:usize=68;
#[derive(Clone)]
pub struct Identity{cid:[u8;32],retry:[u8;32]}
impl Identity{
    pub fn random()->std::io::Result<Self>{
        let mut data=[0u8;64];getrandom::getrandom(&mut data).map_err(|_|std::io::Error::other("QUIC entropy"))?;
        Ok(Self{cid:data[..32].try_into().unwrap(),retry:data[32..].try_into().unwrap()})
    }
    pub fn boot(&self)->[u8;BOOT_LEN]{
        let mut data=[0;BOOT_LEN];data[..4].copy_from_slice(b"SQB1");data[4..36].copy_from_slice(&self.cid);data[36..].copy_from_slice(&self.retry);data
    }
    pub fn from_boot(data:&[u8])->Option<Self>{
        if data.len()!=BOOT_LEN||&data[..4]!=b"SQB1"{return None}
        Some(Self{cid:data[4..36].try_into().ok()?,retry:data[36..].try_into().ok()?})
    }
    pub fn token_key(&self)->Arc<dyn HandshakeTokenKey>{
        Arc::new(hkdf::Salt::new(hkdf::HKDF_SHA256,&[]).extract(&self.retry))
    }
    fn mac(&self,nonce:&[u8])->hmac::Tag{
        hmac::sign(&hmac::Key::new(hmac::HMAC_SHA256,&self.cid),nonce)
    }
    pub fn owns(&self,cid:&[u8])->bool{
        cid.len()==CID_LEN&&bool::from(self.mac(&cid[..12]).as_ref()[..8].ct_eq(&cid[12..]))
    }
    pub fn endpoint_config(&self)->EndpointConfig{
        let identity=self.clone();let mut config=EndpointConfig::default();
        config.supported_versions(vec![1]).grease_quic_bit(false);
        config.cid_generator(move||Box::new(Generator(identity.clone())));
        config
    }
}
struct Generator(Identity);
impl ConnectionIdGenerator for Generator{
    fn generate_cid(&mut self)->ConnectionId{
        let mut cid=[0u8;CID_LEN];
        // The trait has no fallible constructor; entropy failure cannot be
        // allowed to silently produce predictable routing identifiers.
        if getrandom::getrandom(&mut cid[..12]).is_err(){std::process::abort()}
        let tag=self.0.mac(&cid[..12]);cid[12..].copy_from_slice(&tag.as_ref()[..8]);
        ConnectionId::new(&cid)
    }
    fn cid_len(&self)->usize{CID_LEN}
    fn cid_lifetime(&self)->Option<Duration>{None}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn identity_scope(){
        let a=Identity::random().unwrap();let b=Identity::random().unwrap();
        let mut g=Generator(a.clone());let cid=g.generate_cid();let next=g.generate_cid();
        assert_ne!(cid,next);assert!(a.owns(&cid));assert!(!b.owns(&cid));
        assert!(Identity::from_boot(&a.boot()).unwrap().owns(&cid));
        let mut wrong=cid.to_vec();wrong[0]^=1;assert!(!a.owns(&wrong));
        assert!(Identity::from_boot(&a.boot()[..10]).is_none());
    }
}
