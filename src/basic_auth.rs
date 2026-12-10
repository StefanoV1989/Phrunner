//! Site-wide Basic authentication. Only actual TLS, never a claimed scheme.
use argon2::{Argon2,PasswordHash,PasswordVerifier};
use base64::{Engine as _,engine::general_purpose::STANDARD};
use axum::http::{header,HeaderMap,HeaderValue,StatusCode};
use serde::Deserialize;
use std::{collections::BTreeMap,sync::Arc};
use tokio::sync::Semaphore;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config{realm:String,users:BTreeMap<String,String>,#[serde(default="default_workers")] max_verifications:usize}
fn default_workers()->usize{4}
pub struct Policy{challenge:HeaderValue,users:Arc<BTreeMap<String,String>>,slots:Arc<Semaphore>}
impl Config{
    pub fn compile(self)->Result<Policy,&'static str>{
        if self.realm.is_empty()||self.realm.len()>128||!self.realm.bytes().all(|b|matches!(b,32..=126)&&b!=b'"'&&b!=b'\\'){
            return Err("invalid Basic auth realm")
        }
        if self.users.is_empty()||self.users.len()>128||!(1..=16).contains(&self.max_verifications){return Err("invalid Basic auth user count or verification limit")}
        for (user,hash) in &self.users{
            if user.is_empty()||user.len()>128||!user.bytes().all(|b|matches!(b,33..=126)&&b!=b':'){return Err("invalid Basic auth username")}
            if hash.len()>256{return Err("invalid Basic auth password hash")}
            let parsed=PasswordHash::new(hash).map_err(|_|"invalid Basic auth password hash")?;
            // Fixed resource envelope; no unbounded PHC-controlled parameters.
            if parsed.algorithm.as_str()!="argon2id"||parsed.version!=Some(19)||
                parsed.params.iter().count()!=3||parsed.params.get_decimal("m")!=Some(19456)||
                parsed.params.get_decimal("t")!=Some(2)||parsed.params.get_decimal("p")!=Some(1)||
                parsed.salt.is_none_or(|s|s.as_str().len()<16||s.as_str().len()>64)||
                parsed.hash.is_none_or(|h|h.len()!=32){return Err("Basic auth requires Argon2id v19 m=19456,t=2,p=1, 32-byte output and salt")}
        }
        let challenge=HeaderValue::from_str(&format!("Basic realm=\"{}\", charset=\"UTF-8\"",self.realm)).map_err(|_|"invalid Basic auth challenge")?;
        Ok(Policy{challenge,users:Arc::new(self.users),slots:Arc::new(Semaphore::new(self.max_verifications))})
    }
}
impl Policy{
    pub fn challenge(&self)->HeaderValue{self.challenge.clone()}
    pub async fn verify(&self,tls:bool,headers:&HeaderMap)->Result<(),StatusCode>{
        if !tls{return Err(StatusCode::FORBIDDEN)}
        if headers.get_all(header::CONNECTION).iter().any(|h|h.to_str().map_or(true,|s|s.split(',').any(|n|n.trim().eq_ignore_ascii_case("authorization")))){
            return Err(StatusCode::BAD_REQUEST)
        }
        let mut values=headers.get_all(header::AUTHORIZATION).iter();
        let value=values.next().ok_or(StatusCode::UNAUTHORIZED)?;
        if values.next().is_some(){return Err(StatusCode::BAD_REQUEST)}
        let value=value.to_str().map_err(|_|StatusCode::UNAUTHORIZED)?;
        let (scheme,encoded)=value.split_once(' ').ok_or(StatusCode::UNAUTHORIZED)?;
        if !scheme.eq_ignore_ascii_case("Basic")||encoded.len()>2048{return Err(StatusCode::UNAUTHORIZED)}
        let decoded=STANDARD.decode(encoded).map_err(|_|StatusCode::UNAUTHORIZED)?;
        let credentials=std::str::from_utf8(&decoded).map_err(|_|StatusCode::UNAUTHORIZED)?;
        let (username,password)=credentials.split_once(':').ok_or(StatusCode::UNAUTHORIZED)?;
        if username.len()>128||password.is_empty()||password.len()>1024{return Err(StatusCode::UNAUTHORIZED)}
        let permit=self.slots.clone().try_acquire_owned().map_err(|_|StatusCode::SERVICE_UNAVAILABLE)?;
        let users=self.users.clone();let username=username.to_owned();let password=password.to_owned();
        let accepted=tokio::task::spawn_blocking(move||{
            let _permit=permit;
            let existing=users.get(&username);
            // Perform a real, identically configured verification for unknown
            // users too; do not expose account existence through fast misses.
            let hash=existing.unwrap_or_else(||users.values().next().expect("nonempty auth users"));
            let Ok(hash)=PasswordHash::new(hash)else{return false};
            let verified=Argon2::default().verify_password(password.as_bytes(),&hash).is_ok();
            verified&&existing.is_some()
        }).await.map_err(|_|StatusCode::SERVICE_UNAVAILABLE)?;
        if accepted{Ok(())}else{Err(StatusCode::UNAUTHORIZED)}
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    use argon2::{PasswordHasher,password_hash::SaltString};
    #[tokio::test]
    async fn auth(){
        let salt=SaltString::encode_b64(b"0123456789abcdef").unwrap();
        let hash=Argon2::default().hash_password(b"secret",&salt).unwrap().to_string();
        let p=Config{realm:"Private".into(),users:BTreeMap::from([("user".into(),hash)]),max_verifications:1}.compile().unwrap();
        let mut h=HeaderMap::new();
        assert_eq!(p.verify(true,&h).await,Err(StatusCode::UNAUTHORIZED));
        h.insert(header::AUTHORIZATION,HeaderValue::from_static("Basic dXNlcjpzZWNyZXQ="));
        assert_eq!(p.verify(false,&h).await,Err(StatusCode::FORBIDDEN));
        assert_eq!(p.verify(true,&h).await,Ok(()));
        h.append(header::AUTHORIZATION,HeaderValue::from_static("Basic dXNlcjpzZWNyZXQ="));
        assert_eq!(p.verify(true,&h).await,Err(StatusCode::BAD_REQUEST));
        h.clear();h.insert(header::AUTHORIZATION,HeaderValue::from_static("Basic bm9ib2R5OnNlY3JldA=="));
        assert_eq!(p.verify(true,&h).await,Err(StatusCode::UNAUTHORIZED));
    }
}
