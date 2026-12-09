//! Management-only ACME client. No PHP, request-path hooks or arbitrary CA URLs.
use sha2::{Digest,Sha256};
use instant_acme::{Account,AccountCredentials,CertificateIdentifier,AuthorizationStatus,ChallengeType,Identifier,NewAccount,NewOrder,OrderStatus,RetryPolicy};
use std::{collections::HashSet,fs::{self,File,OpenOptions},io::{self,Read,Write},os::{fd::AsRawFd,unix::fs::{DirBuilderExt,MetadataExt,OpenOptionsExt,PermissionsExt}},path::{Path,PathBuf},time::Duration};
type Result<T>=std::result::Result<T,Box<dyn std::error::Error>>;
const PRODUCTION:&str="https://acme-v02.api.letsencrypt.org/directory";
const STAGING:&str="https://acme-staging-v02.api.letsencrypt.org/directory";

fn bad(s:&'static str)->io::Error{io::Error::new(io::ErrorKind::InvalidData,s)}
// All callers pass administrator-protected, canonical directories. The lock
// spans both native modes and the explicit external client, per webroot.
pub(crate) fn lock(dir:&Path)->Result<File>{
    let f=OpenOptions::new().read(true).write(true).create(true).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(dir.join(".saker-acme.lock"))?;
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600{return Err(bad("invalid ACME lock").into())}
    if unsafe{libc::flock(f.as_raw_fd(),libc::LOCK_EX|libc::LOCK_NB)}!=0{return Err(bad("ACME issuance already running for webroot").into())}
    Ok(f)
}
fn private_dir(path:&Path)->Result<()>{
    match fs::DirBuilder::new().mode(0o700).create(path){
        Ok(())=>{},Err(e) if e.kind()==io::ErrorKind::AlreadyExists=>{},Err(e)=>return Err(e.into())
    }
    let m=fs::symlink_metadata(path)?;
    if !m.is_dir()||m.uid()!=0||m.mode()&0o777!=0o700||fs::canonicalize(path)?!=path{
        return Err(bad("invalid private ACME state directory").into())
    }
    File::open(path.parent().ok_or("missing ACME state parent")?)?.sync_all()?;
    Ok(())
}
fn create(path:&Path,bytes:&[u8],mode:u32)->Result<()>{
    let mut f=OpenOptions::new().write(true).create_new(true).mode(mode)
        .custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path)?;
    let result=(||->io::Result<()>{f.write_all(bytes)?;f.set_permissions(fs::Permissions::from_mode(mode))?;f.sync_all()})();
    if result.is_err(){let _=fs::remove_file(path);}
    result.map_err(Into::into)
}
fn load_account(path:&Path)->Result<Option<AccountCredentials>>{
    let f=match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path){
        Ok(f)=>f,Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(None),Err(e)=>return Err(e.into())
    };
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()>65536{return Err(bad("invalid ACME account file").into())}
    let mut bytes=Vec::new();f.take(65537).read_to_end(&mut bytes)?;
    if bytes.len()>65536{return Err(bad("ACME account file too large").into())}
    serde_json::from_slice(&bytes).map(Some).map_err(|_|bad("invalid ACME account credentials").into())
}
fn store_account(path:&Path,credentials:&AccountCredentials)->Result<()>{
    let data=serde_json::to_vec(credentials).map_err(|_|bad("ACME account serialization failed"))?;
    if data.len()>65536{return Err(bad("ACME account file too large").into())}
    let temp=path.with_extension(format!("tmp-{}",std::process::id()));
    create(&temp,&data,0o600)?;
    // Atomic no-clobber publication; never overwrite an existing account.
    let result=fs::hard_link(&temp,path);
    let _=fs::remove_file(&temp);
    result?;
    File::open(path.parent().ok_or("missing ACME account parent")?)?.sync_all()?;
    Ok(())
}
fn valid_authorization(token:&str,value:&str)->bool{
    crate::acme_http01::token(token)&&value.split_once('.').is_some_and(|(p,thumb)|p==token&&thumb.len()==43&&crate::acme_http01::token(thumb))
}
#[derive(Default)]
struct Challenges{paths:Vec<PathBuf>}
impl Challenges{
    fn add(&mut self,dir:&Path,token:&str,value:&str)->Result<()>{
        if !valid_authorization(token,value){return Err(bad("invalid ACME challenge material").into())}
        let path=dir.join(token);
        create(&path,value.as_bytes(),0o644)?;
        self.paths.push(path);
        Ok(())
    }
}
impl Drop for Challenges{
    fn drop(&mut self){for path in &self.paths{let _=fs::remove_file(path);}}
}
async fn order(dir:&Path,state:&Path,hosts:&[String],email:&str,staging:bool,replaces:Option<CertificateIdentifier<'static>>)->Result<(String,String)>{
    let account_path=state.join(if staging{"staging-account.json"}else{"production-account.json"});
    let directory=if staging{STAGING}else{PRODUCTION};
    let builder=Account::builder().map_err(|_|bad("ACME HTTPS client initialization failed"))?;
    let account=if let Some(credentials)=load_account(&account_path)?{
        builder.from_credentials(credentials).await.map_err(|_|bad("ACME account restoration failed"))?
    }else{
        let contact=format!("mailto:{email}");
        let (account,credentials)=builder.create(&NewAccount{contact:&[&contact],terms_of_service_agreed:true,only_return_existing:false},directory.to_owned(),None).await
            .map_err(|_|bad("ACME account creation failed"))?;
        store_account(&account_path,&credentials)?;
        account
    };
    let identifiers=hosts.iter().cloned().map(Identifier::Dns).collect::<Vec<_>>();
    let mut request=NewOrder::new(&identifiers);
    if let Some(previous)=replaces{request=request.replaces(previous);}
    let mut order=account.new_order(&request).await.map_err(|_|bad("ACME order creation failed"))?;
    let mut challenges=Challenges::default();
    let mut seen=HashSet::new();
    {
        let mut auths=order.authorizations();
        while let Some(result)=auths.next().await{
            let mut auth=result.map_err(|_|bad("ACME authorization retrieval failed"))?;
            let id=auth.identifier();
            let name=match id.identifier{Identifier::Dns(h) if !id.wildcard=>h.to_ascii_lowercase(),_=>return Err(bad("unexpected ACME identifier").into())};
            if !hosts.contains(&name)||!seen.insert(name){return Err(bad("ACME authorization outside configured allowlist").into())}
            match auth.status{
                AuthorizationStatus::Valid=>continue,
                AuthorizationStatus::Pending=>{},
                _=>return Err(bad("ACME authorization is not pending or valid").into())
            }
            let mut challenge=auth.challenge(ChallengeType::Http01).ok_or_else(||bad("ACME HTTP-01 challenge unavailable"))?;
            let authorization=challenge.key_authorization();
            challenges.add(dir,&challenge.token,authorization.as_str())?;
            challenge.set_ready().await.map_err(|_|bad("ACME challenge notification failed"))?;
        }
    }
    if seen.len()!=hosts.len(){return Err(bad("ACME order did not authorize every configured host").into())}
    let retry=RetryPolicy::default();
    if order.poll_ready(&retry).await.map_err(|_|bad("ACME authorization failed or timed out"))?!=OrderStatus::Ready{
        return Err(bad("ACME order not ready").into())
    }
    let key=order.finalize().await.map_err(|_|bad("ACME order finalization failed"))?;
    let cert=order.poll_certificate(&retry).await.map_err(|_|bad("ACME certificate retrieval failed"))?;
    if key.is_empty()||key.len()>65536||cert.is_empty()||cert.len()>1024*1024{return Err(bad("ACME certificate material size invalid").into())}
    Ok((cert,key))
}
// Production and staging accounts never share credentials or output paths.
// Staging returns no deployable material. All CA failures are sanitized.
pub(crate) fn issue(dir:&Path,deploy_dir:&Path,lineage:&str,hosts:&[String],email:&str,staging:bool,replaces:Option<CertificateIdentifier<'static>>,recovery:Option<&RecoveryScope>)->Result<Option<(PathBuf,PathBuf)>>{
    let state=deploy_dir.join(format!(".{lineage}.acme"));
    private_dir(&state)?;
    let _=rustls::crypto::ring::default_provider().install_default();
    let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build()?;
    let (cert,key)=rt.block_on(async{tokio::time::timeout(Duration::from_secs(300),order(dir,&state,hosts,email,staging,replaces)).await})?
        ?;
    if staging{return Ok(None)}
    let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos();
    let output=state.join(format!("issued-{}-{stamp}",std::process::id()));
    // Unique directory; never reuse a previous issuance's private key.
    fs::DirBuilder::new().mode(0o700).create(&output)?;
    let cert_path=output.join("fullchain.pem");let key_path=output.join("privkey.pem");
    create(&cert_path,cert.as_bytes(),0o600)?;
    create(&key_path,key.as_bytes(),0o600)?;
    File::open(&output)?.sync_all()?;
    // A receipt identifies a leaf issued by this exact native account lineage.
    // Never send ARI replacement identifiers for unrelated manual certificates.
    let leaf=crate::acme_policy::leaf_bytes(cert.as_bytes())?;
    let receipt=state.join(format!("leaf-{}",leaf.digest));
    match fs::symlink_metadata(&receipt){Err(e) if e.kind()==io::ErrorKind::NotFound=>create(&receipt,b"native-production\n",0o600)?,Ok(_)=>{check_receipt(&receipt)?;},Err(e)=>return Err(e.into())}
    File::open(&state)?.sync_all()?;
    // Publish a recovery receipt before returning material to the supervisor.
    // This precedes any deployment publication; staging never reaches here.
    if let Some(scope)=recovery{
        let record=IssuedRecovery{scope:scope.clone(),directory:output.file_name().and_then(|n|n.to_str()).ok_or("invalid issuance directory")?.to_owned(),
            cert_sha256:sha256(cert.as_bytes()),key_sha256:sha256(key.as_bytes())};
        replace_state(&state.join("issued-recovery.json"),&serde_json::to_vec(&record)?)?;
    }
    Ok(Some((cert_path,key_path)))
}
fn private_read(path:&Path)->Result<Option<Vec<u8>>>{private_read_limit(path,65536)}
fn private_read_limit(path:&Path,limit:u64)->Result<Option<Vec<u8>>>{
    let f=match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path){
        Ok(f)=>f,Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(None),Err(e)=>return Err(e.into())
    };
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=0||m.nlink()!=1||m.mode()&0o777!=0o600||m.len()>limit{return Err(bad("invalid private ACME renewal state").into())}
    let mut data=Vec::new();f.take(limit+1).read_to_end(&mut data)?;
    if data.len() as u64>limit{return Err(bad("ACME renewal state too large").into())}
    Ok(Some(data))
}
#[derive(Clone,Debug,serde::Serialize,serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct RenewalAttempt{
    pub leaf:String,
    pub attempts:u32,
    pub started:i64,
    pub next_retry:i64,
    pub outcome:Outcome,
}
#[derive(Clone,Copy,Debug,serde::Serialize,serde::Deserialize,PartialEq,Eq)]
#[serde(rename_all="kebab-case")]
pub(crate) enum Outcome{Attempting,Failed,PublicationRequested}
fn check_private_dir(path:&Path)->Result<bool>{
    let m=match fs::symlink_metadata(path){Ok(m)=>m,Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(false),Err(e)=>return Err(e.into())};
    if !m.is_dir()||m.uid()!=0||m.mode()&0o777!=0o700||fs::canonicalize(path)?!=path{
        return Err(bad("invalid private ACME renewal directory").into())
    }
    Ok(true)
}
#[derive(Clone,Debug,PartialEq,Eq,serde::Serialize,serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct RecoveryScope{
    pub leaf:String,
    pub master_sha256:String,
    pub source_sha256:String,
}
#[derive(serde::Serialize,serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct IssuedRecovery{
    scope:RecoveryScope,
    directory:String,
    cert_sha256:String,
    key_sha256:String,
}
fn sha256(data:&[u8])->String{format!("{:x}",Sha256::digest(data))}
fn valid_digest(s:&str)->bool{s.len()==64&&s.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))}
fn valid_issued_dir(s:&str)->bool{
    let Some((pid,stamp))=s.strip_prefix("issued-").and_then(|n|n.split_once('-'))else{return false};
    !pid.is_empty()&&pid.len()<=10&&pid.bytes().all(|b|b.is_ascii_digit())&&
        !stamp.is_empty()&&stamp.len()<=39&&stamp.bytes().all(|b|b.is_ascii_digit())
}
// Caller holds the per-webroot lock. A receipt never authorizes deployment:
// existing rotation must still verify key, trust, aliases, expiry and source.
pub(crate) fn recover_issued(deploy_dir:&Path,lineage:&str,scope:&RecoveryScope,now:i64)->Result<Option<(PathBuf,PathBuf)>>{
    let state=deploy_dir.join(format!(".{lineage}.acme"));
    if !check_private_dir(&state)?{return Ok(None)}
    let Some(bytes)=private_read(&state.join("issued-recovery.json"))?else{return Ok(None)};
    let record:IssuedRecovery=serde_json::from_slice(&bytes).map_err(|_|bad("invalid issued ACME recovery receipt"))?;
    if !(record.scope.leaf=="pending"||valid_digest(&record.scope.leaf))||
        !valid_digest(&record.scope.master_sha256)||!valid_digest(&record.scope.source_sha256)||
        !valid_digest(&record.cert_sha256)||!valid_digest(&record.key_sha256)||!valid_issued_dir(&record.directory){
        return Err(bad("invalid ACME recovery receipt fields").into())
    }
    // An accepted replacement starts a different leaf lifecycle. Never reuse
    // a pending receipt from an earlier leaf against that new active leaf.
    if record.scope.leaf!=scope.leaf{return Ok(None)}
    if record.scope!=*scope{return Err(bad("issued certificate source changed; administrator reconciliation required").into())}
    let output=state.join(record.directory);
    if !check_private_dir(&output)?{return Err(bad("missing issued ACME recovery directory").into())}
    let cert=output.join("fullchain.pem");let key=output.join("privkey.pem");
    let cert_bytes=private_read_limit(&cert,1024*1024)?.ok_or("missing issued certificate")?;
    let key_bytes=private_read(&key)?.ok_or("missing issued private key")?;
    if sha256(&cert_bytes)!=record.cert_sha256||sha256(&key_bytes)!=record.key_sha256{return Err(bad("issued ACME recovery digest mismatch").into())}
    let leaf=crate::acme_policy::leaf_bytes(&cert_bytes)?;
    if !check_receipt(&state.join(format!("leaf-{}",leaf.digest)))?{return Err(bad("missing native issuance receipt").into())}
    if leaf.end<=now.saturating_add(300){return Ok(None)}
    if leaf.start>now{return Err(bad("issued ACME certificate not yet valid").into())}
    Ok(Some((cert,key)))
}
fn renewal_path(deploy_dir:&Path,lineage:&str)->PathBuf{
    deploy_dir.join(format!(".{lineage}.acme")).join("renewal-attempt.json")
}
pub(crate) fn renewal_status(deploy_dir:&Path,lineage:&str,leaf:&str)->Result<Option<RenewalAttempt>>{
    let path=renewal_path(deploy_dir,lineage);
    if !check_private_dir(path.parent().ok_or("missing ACME renewal parent")?)?{return Ok(None)}
    let Some(bytes)=private_read(&path)?else{return Ok(None)};
    let state:RenewalAttempt=serde_json::from_slice(&bytes).map_err(|_|bad("invalid ACME renewal attempt state"))?;
    if state.attempts==0||state.started<0||state.next_retry<state.started||state.next_retry-state.started>86400||
        !(state.leaf=="pending"||state.leaf.len()==64&&state.leaf.bytes().all(|b|b.is_ascii_hexdigit())){
        return Err(bad("invalid ACME renewal attempt bounds").into())
    }
    if state.leaf!=leaf{return Ok(None)}
    Ok(Some(state))
}
pub(crate) fn renewal_begin(deploy_dir:&Path,lineage:&str,leaf:&str,now:i64)->Result<Option<RenewalAttempt>>{
    let previous=renewal_status(deploy_dir,lineage,leaf)?;
    if previous.as_ref().is_some_and(|r|now<r.next_retry){return Ok(None)}
    let attempts=previous.map_or(1,|r|r.attempts.saturating_add(1));
    let next_retry=now.checked_add(crate::acme_policy::retry_delay(attempts,crate::acme_policy::entropy()?)).ok_or("renewal retry time overflow")?;
    let state=RenewalAttempt{leaf:leaf.to_owned(),attempts,started:now,next_retry,outcome:Outcome::Attempting};
    let path=renewal_path(deploy_dir,lineage);
    private_dir(path.parent().ok_or("missing ACME renewal directory")?)?;
    // Persist before network I/O so interruption cannot bypass backoff.
    replace_state(&path,&serde_json::to_vec(&state)?)?;
    Ok(Some(state))
}
pub(crate) fn renewal_finish(deploy_dir:&Path,lineage:&str,mut attempt:RenewalAttempt,success:bool)->Result<()>{
    attempt.outcome=if success{Outcome::PublicationRequested}else{Outcome::Failed};
    replace_state(&renewal_path(deploy_dir,lineage),&serde_json::to_vec(&attempt)?)
}
pub(crate) fn cached_ari(deploy_dir:&Path,lineage:&str,leaf:&crate::acme_policy::Leaf)->Result<Option<i64>>{
    let state=deploy_dir.join(format!(".{lineage}.acme"));
    if !check_private_dir(&state)?{return Ok(None)}
    if !check_receipt(&state.join(format!("leaf-{}",leaf.digest)))?{return Ok(None)}
    let Some(bytes)=private_read(&state.join(format!("ari-{}.json",leaf.digest)))?else{return Ok(None)};
    let schedule:crate::acme_policy::AriSchedule=serde_json::from_slice(&bytes).map_err(|_|bad("invalid ARI schedule"))?;
    if schedule.end<=schedule.start||schedule.target>schedule.end||schedule.refresh<0{return Err(bad("invalid cached ARI window").into())}
    Ok(Some(schedule.target.min(crate::acme_policy::latest(leaf.start,leaf.end)?)))
}
fn check_receipt(path:&Path)->Result<bool>{
    match private_read(path)?{None=>Ok(false),Some(v) if v==b"native-production\n"=>Ok(true),Some(_)=>Err(bad("invalid ACME leaf receipt").into())}
}
fn replace_state(path:&Path,data:&[u8])->Result<()>{
    let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos();
    let tmp=path.with_extension(format!("tmp-{}-{stamp}",std::process::id()));
    create(&tmp,data,0o600)?;
    let r=fs::rename(&tmp,path);if r.is_err(){let _=fs::remove_file(&tmp);}r?;
    File::open(path.parent().ok_or("missing ARI state parent")?)?.sync_all()?;
    Ok(())
}
// The caller holds the per-webroot issuance lock. Only recognized production
// leaves get ARI; imported/old certificates use percentage until native issuance.
pub(crate) fn ari(deploy_dir:&Path,lineage:&str,leaf:&crate::acme_policy::Leaf,now:i64)->Result<Option<i64>>{
    use crate::acme_policy::{AriSchedule,ari_target,entropy,latest};
    let Some(id)=leaf.id.as_ref()else{return Ok(None)};
    let state=deploy_dir.join(format!(".{lineage}.acme"));
    match fs::symlink_metadata(&state){Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(None),Err(e)=>return Err(e.into()),Ok(_)=>private_dir(&state)?}
    if !check_receipt(&state.join(format!("leaf-{}",leaf.digest)))?{return Ok(None)}
    let Some(credentials)=load_account(&state.join("production-account.json"))?else{return Ok(None)};
    let path=state.join(format!("ari-{}.json",leaf.digest));
    let old=private_read(&path)?.map(|bytes|serde_json::from_slice::<AriSchedule>(&bytes)).transpose().map_err(|_|bad("invalid ARI schedule"))?;
    let limit=latest(leaf.start,leaf.end)?;
    if let Some(s)=old.as_ref(){
        if s.end<=s.start||s.target>s.end||s.refresh<0{return Err(bad("invalid cached ARI window").into())}
        if now<s.refresh{return Ok(Some(s.target.min(limit)))}
    }
    let _=rustls::crypto::ring::default_provider().install_default();
    let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build()?;
    let result=rt.block_on(async{
        tokio::time::timeout(Duration::from_secs(20),async{
            let builder=Account::builder().map_err(|_|bad("ARI client initialization failed"))?;
            let account=builder.from_credentials(credentials).await.map_err(|_|bad("ARI account restoration failed"))?;
            account.renewal_info(id).await.map_err(|_|bad("ARI information unavailable"))
        }).await
    });
    let (info,retry)=match result{
        Ok(Ok(pair))=>pair,
        _=>{eprintln!("SAKER_ACME_ARI_UNAVAILABLE fallback=percent_or_cached");return Ok(old.map(|s|s.target.min(limit)))}
    };
    let start=info.suggested_window.start.unix_timestamp();let end=info.suggested_window.end.unix_timestamp();
    let target=ari_target(start,end,now,limit,entropy()?,old.as_ref())?;
    // Never schedule beyond expiry safety margin; honor Retry-After between
    // fetches, but the periodic service may observe a due time sooner.
    let refresh=now.saturating_add(i64::try_from(retry.as_secs()).unwrap_or(i64::MAX).max(60));
    let schedule=AriSchedule{start,end,target,refresh};
    replace_state(&path,&serde_json::to_vec(&schedule)?)?;
    Ok(Some(target))
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn recovery_names_are_local_and_bounded(){
        assert!(valid_issued_dir("issued-123-1780000000000000000"));
        for s in ["../issued-1-2","issued-1-2/","issued--2","issued-1-","issued-1-2-3","/issued-1-2","issued-abc-1"]{assert!(!valid_issued_dir(s));}
        assert!(valid_digest(&"a".repeat(64)));assert!(!valid_digest(&"G".repeat(64)));
    }
    #[test]
    fn challenge_cleanup_no_overwrite_or_traversal(){
        let nonce=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let dir=std::env::temp_dir().join(format!("saker-acme-test-{}-{nonce}",std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let t="abcdefghijklmnopqrstuvwxyz0123456789";
        let value=format!("{t}.{}","x".repeat(43));
        {
            let mut c=Challenges::default();
            assert!(c.add(&dir,"../not-allowed",&value).is_err());
            assert!(c.add(&dir,t,"invalid").is_err());
            c.add(&dir,t,&value).unwrap();
            assert_eq!(fs::read_to_string(dir.join(t)).unwrap(),value);
            assert_eq!(fs::metadata(dir.join(t)).unwrap().mode()&0o777,0o644);
            assert!(c.add(&dir,t,&value).is_err());
        }
        assert!(!dir.join(t).exists());
        fs::remove_dir(dir).unwrap();
    }
}
