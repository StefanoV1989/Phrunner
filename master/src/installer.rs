//! Release installer foundation. No execution of package payloads and no
//! host mutations in inventory/plan/check. A trusted external digest is
//! mandatory; a checksum supplied by the same untrusted archive is not trust.
use serde::{Deserialize,Serialize};
use sha2::{Digest,Sha256};
use std::{collections::{BTreeMap,BTreeSet},fs::{self,File,OpenOptions},io::{self,Read,Write},os::unix::fs::{MetadataExt,OpenOptionsExt},path::{Path,PathBuf}};
const MANIFEST:&str="release-manifest.json";
const MAX_MANIFEST:u64=65536;
const MAX_FILE:u64=512*1024*1024;
const PAYLOAD:[(&str,u32);5]=[("phrunner",0o555),("phrunner-master",0o555),("php-cli",0o555),("sakerserver",0o555),("php.ini",0o644)];
const DESTINATIONS:[&str;5]=["/opt/saker","/etc/saker","/var/lib/saker","/usr/local/bin/sakerserver","/etc/systemd/system/sakerserver.service"];
fn invalid(s:&str)->io::Error{io::Error::new(io::ErrorKind::InvalidInput,s)}
fn digest_valid(s:&str)->bool{s.len()==64&&s.bytes().all(|b|b.is_ascii_digit()||matches!(b,b'a'..=b'f'))}
fn safe_id(s:&str)->bool{!s.is_empty()&&s.len()<=80&&s.as_bytes()[0].is_ascii_alphanumeric()&&s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'.'|b'-'|b'_'))}
#[derive(Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry{sha256:String,bytes:u64,mode:u32}
#[derive(Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest{schema:u32,product:String,release:String,os:String,architecture:String,files:BTreeMap<String,Entry>}
fn regular(path:&Path,max:u64)->io::Result<File>{
    let f=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path)?;
    let m=f.metadata()?;
    if !m.is_file()||m.nlink()!=1||m.len()>max||m.mode()&0o7000!=0{return Err(invalid("invalid release payload file"))}
    Ok(f)
}
fn hash_file(path:&Path,mode:u32)->io::Result<Entry>{
    let mut f=regular(path,MAX_FILE)?;
    let before=f.metadata()?;
    if mode==0o555&&before.mode()&0o111==0{return Err(invalid("release executable lacks execute bit"))}
    let mut h=Sha256::new();let mut bytes=0u64;let mut buf=[0u8;65536];
    loop{let n=f.read(&mut buf)?;if n==0{break}bytes+=n as u64;if bytes>MAX_FILE{return Err(invalid("release payload exceeds size limit"))}h.update(&buf[..n]);}
    let after=f.metadata()?;
    if bytes!=before.len()||after.len()!=before.len()||after.mtime()!=before.mtime()||after.mtime_nsec()!=before.mtime_nsec()||after.ctime()!=before.ctime()||after.ctime_nsec()!=before.ctime_nsec(){return Err(invalid("release payload changed while reading"))}
    Ok(Entry{sha256:format!("{:x}",h.finalize()),bytes,mode})
}
fn package_dir(path:&Path)->io::Result<PathBuf>{
    let root=fs::canonicalize(path)?;
    if !root.is_dir(){return Err(invalid("release package must be an unpacked directory"))}
    Ok(root)
}
fn make_manifest(root:&Path,id:&str)->io::Result<Manifest>{
    if !safe_id(id){return Err(invalid("invalid release identifier"))}
    let mut files=BTreeMap::new();
    for (name,mode) in PAYLOAD{files.insert(name.to_owned(),hash_file(&root.join(name),mode)?);}
    Ok(Manifest{schema:1,product:"saker-server".into(),release:id.into(),os:"linux".into(),architecture:std::env::consts::ARCH.into(),files})
}
fn verify(root:&Path,expected:&str)->io::Result<Manifest>{
    if !digest_valid(expected){return Err(invalid("trusted manifest SHA256 required"))}
    let mut bytes=Vec::new();regular(&root.join(MANIFEST),MAX_MANIFEST)?.take(MAX_MANIFEST+1).read_to_end(&mut bytes)?;
    if bytes.len() as u64>MAX_MANIFEST||format!("{:x}",Sha256::digest(&bytes))!=expected{return Err(invalid("release manifest checksum mismatch"))}
    let m:Manifest=serde_json::from_slice(&bytes).map_err(io::Error::other)?;
    if m.schema!=1||m.product!="saker-server"||!safe_id(&m.release)||m.os!="linux"||m.architecture!=std::env::consts::ARCH||m.files.len()!=PAYLOAD.len(){return Err(invalid("unsupported release manifest identity or payload count"))}
    for (name,mode) in PAYLOAD{
        let entry=m.files.get(name).ok_or_else(||invalid("missing required release payload"))?;
        if entry.mode!=mode||!digest_valid(&entry.sha256)||entry.bytes==0||entry.bytes>MAX_FILE{return Err(invalid("invalid release payload metadata"))}
        let actual=hash_file(&root.join(name),mode)?;
        if actual.bytes!=entry.bytes||actual.sha256!=entry.sha256{return Err(invalid("release payload checksum mismatch"))}
    }
    Ok(m)
}
fn presence(path:&Path)->io::Result<serde_json::Value>{
    match fs::symlink_metadata(path){
        Ok(m)=>Ok(serde_json::json!({"path":path,"occupied":true,"kind":if m.file_type().is_symlink(){"symlink"}else if m.is_dir(){"directory"}else if m.is_file(){"file"}else{"other"},"uid":m.uid(),"mode":m.mode()&0o7777})),
        Err(e) if e.kind()==io::ErrorKind::NotFound=>Ok(serde_json::json!({"path":path,"occupied":false})),
        Err(e)=>Err(e)
    }
}
fn cli_candidates()->BTreeSet<PathBuf>{
    let mut paths=BTreeSet::new();
    if let Some(path)=std::env::var_os("PATH"){
        for p in std::env::split_paths(&path){paths.insert(if p.as_os_str().is_empty(){PathBuf::from(".")}else{p}.join("sakerserver"));}
    }
    for dir in ["/usr/local/bin","/usr/local/sbin","/usr/bin","/usr/sbin","/bin","/sbin","/opt/saker/bin"]{paths.insert(Path::new(dir).join("sakerserver"));}
    paths
}
fn inventory()->io::Result<serde_json::Value>{
    let destinations=DESTINATIONS.iter().map(|p|presence(Path::new(p))).collect::<io::Result<Vec<_>>>()?;
    let mut collisions=Vec::new();
    for path in cli_candidates(){let found=presence(&path)?;if found["occupied"]==true{collisions.push(found);}}
    let controllers=fs::read_to_string("/sys/fs/cgroup/cgroup.controllers").ok();
    let cgroup_v2=controllers.is_some();
    let required_controllers=controllers.as_deref().is_some_and(|s|["cpu","memory","pids"].iter().all(|c|s.split_whitespace().any(|v|v==*c)));
    let systemd=Path::new("/run/systemd/system").is_dir();
    let root=unsafe{libc::geteuid()}==0;
    let blockers=destinations.iter().any(|x|x["occupied"]==true)||!collisions.is_empty()||!required_controllers||!systemd||std::env::consts::OS!="linux";
    Ok(serde_json::json!({"schema":1,"os":std::env::consts::OS,"architecture":std::env::consts::ARCH,"root":root,"systemd_detected":systemd,"cgroup_v2_detected":cgroup_v2,"required_controllers_detected":required_controllers,"destinations":destinations,"cli_collisions":collisions,"first_install_blocked":blockers,"activation_performed":false,"note":"Read-only snapshot. Existing destinations are unclassified; never assume ownership. Systemd delegation, dependencies, sockets, disk space and ownership must be rechecked before activation."}))
}
// Stage a content-addressed release into an administrator-provisioned store.
// No activation, global command, systemd change or config mutation.
// Source directory may be untrusted: copy only allowlisted regular files,
// then verify the actual root-owned copy before publishing it atomically.
fn stage(root:&Path,expected:&str,store:&Path)->io::Result<PathBuf>{
    use std::{ffi::CString,os::unix::{ffi::OsStrExt,fs::{DirBuilderExt,PermissionsExt}}};
    if unsafe{libc::geteuid()}!=0{return Err(io::Error::new(io::ErrorKind::PermissionDenied,"release staging requires root"))}
    if !store.is_absolute()||store==Path::new("/")||fs::canonicalize(store)?!=store{return Err(invalid("release store must be an existing canonical absolute directory"))}
    for p in store.ancestors(){
        let m=fs::symlink_metadata(p)?;
        if !m.is_dir()||m.uid()!=0||m.mode()&0o022!=0{return Err(invalid("release store and ancestors must be protected root-owned directories"))}
    }
    verify(root,expected)?;
    let destination=store.join(expected);
    match fs::symlink_metadata(&destination){
        Ok(_)=>return Err(io::Error::new(io::ErrorKind::AlreadyExists,"release destination occupied; no overwrite")),
        Err(e) if e.kind()==io::ErrorKind::NotFound=>{},
        Err(e)=>return Err(e)
    }
    let mut nonce=[0u8;16];getrandom::getrandom(&mut nonce).map_err(|_|invalid("release staging nonce unavailable"))?;
    let tmp=store.join(format!(".stage-{:032x}",u128::from_le_bytes(nonce)));
    fs::DirBuilder::new().mode(0o700).create(&tmp)?;
    let result=(||->io::Result<()>{
        for (name,mode,max) in PAYLOAD.iter().map(|(n,m)|(*n,*m,MAX_FILE)).chain([(MANIFEST,0o644,MAX_MANIFEST)]){
            let source=regular(&root.join(name),max)?;
            let mut out=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(tmp.join(name))?;
            let copied=io::copy(&mut source.take(max+1),&mut out)?;
            if copied>max{return Err(invalid("release source exceeded size bound during staging"))}
            out.set_permissions(fs::Permissions::from_mode(mode))?;
            out.sync_all()?;
        }
        verify(&tmp,expected)?;
        fs::set_permissions(&tmp,fs::Permissions::from_mode(0o755))?;
        File::open(&tmp)?.sync_all()?;
        let from=CString::new(tmp.as_os_str().as_bytes()).map_err(|_|invalid("invalid staging path"))?;
        let to=CString::new(destination.as_os_str().as_bytes()).map_err(|_|invalid("invalid release destination"))?;
        // RENAME_NOREPLACE is mandatory. No fallback to overwriting rename.
        if unsafe{libc::syscall(libc::SYS_renameat2,libc::AT_FDCWD,from.as_ptr(),libc::AT_FDCWD,to.as_ptr(),libc::RENAME_NOREPLACE)}!=0{return Err(io::Error::last_os_error())}
        File::open(store)?.sync_all()?;
        Ok(())
    })();
    if result.is_err(){let _=fs::remove_dir_all(&tmp);}
    result?;
    Ok(destination)
}
// Standalone install ownership. A protected ledger is required; never
// adopt an existing directory or a dpkg-owned installation automatically.
const OWNER:&str="installation.json";
#[derive(Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
struct Ownership{schema:u32,product:String,manager:String,prefix:PathBuf}
fn require_root()->io::Result<()>{
    if unsafe{libc::geteuid()}!=0{return Err(io::Error::new(io::ErrorKind::PermissionDenied,"installer operation requires root"))}
    Ok(())
}
fn protected_dir(path:&Path)->io::Result<()>{
    if !path.is_absolute()||fs::canonicalize(path)?!=path{return Err(invalid("canonical absolute protected directory required"))}
    for p in path.ancestors(){
        let m=fs::symlink_metadata(p)?;
        if !m.is_dir()||m.uid()!=0||m.mode()&0o022!=0{return Err(invalid("unprotected installation directory"))}
    }
    Ok(())
}
fn rename_new(from:&Path,to:&Path)->io::Result<()>{
    use std::{ffi::CString,os::unix::ffi::OsStrExt};
    let a=CString::new(from.as_os_str().as_bytes()).map_err(|_|invalid("invalid source path"))?;
    let b=CString::new(to.as_os_str().as_bytes()).map_err(|_|invalid("invalid destination path"))?;
    if unsafe{libc::syscall(libc::SYS_renameat2,libc::AT_FDCWD,a.as_ptr(),libc::AT_FDCWD,b.as_ptr(),libc::RENAME_NOREPLACE)}!=0{return Err(io::Error::last_os_error())}
    Ok(())
}
fn init_prefix(prefix:&Path)->io::Result<()>{
    use std::os::unix::fs::{DirBuilderExt,PermissionsExt};
    require_root()?;
    let parent=prefix.parent().ok_or_else(||invalid("missing install parent"))?;
    protected_dir(parent)?;
    if prefix.file_name().and_then(|n|n.to_str()).is_none_or(|n|!safe_id(n))||parent.join(prefix.file_name().unwrap())!=prefix{return Err(invalid("invalid installation prefix"))}
    // The standalone installer must not take over system package directories.
    if !prefix.starts_with("/opt")&&!prefix.starts_with("/var/lib"){return Err(invalid("standalone prefix must be below /opt or /var/lib"))}
    if fs::symlink_metadata(prefix).is_ok(){return Err(io::Error::new(io::ErrorKind::AlreadyExists,"installation prefix occupied; no adoption"))}
    let mut nonce=[0u8;16];getrandom::getrandom(&mut nonce).map_err(|_|invalid("installation nonce unavailable"))?;
    let tmp=parent.join(format!(".saker-init-{:032x}",u128::from_le_bytes(nonce)));
    fs::DirBuilder::new().mode(0o700).create(&tmp)?;
    let result=(||->io::Result<()>{
        fs::DirBuilder::new().mode(0o755).create(tmp.join("releases"))?;
        let owner=Ownership{schema:1,product:"saker-server".into(),manager:"standalone".into(),prefix:prefix.to_owned()};
        let mut file=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(tmp.join(OWNER))?;
        file.write_all(&serde_json::to_vec_pretty(&owner).map_err(io::Error::other)?)?;file.sync_all()?;
        File::open(tmp.join("releases"))?.sync_all()?;
        fs::set_permissions(&tmp,fs::Permissions::from_mode(0o755))?;
        File::open(&tmp)?.sync_all()?;
        rename_new(&tmp,prefix)?;
        File::open(parent)?.sync_all()?;
        Ok(())
    })();
    if result.is_err(){let _=fs::remove_dir_all(&tmp);}
    result
}
fn owned(prefix:&Path)->io::Result<()>{
    require_root()?;protected_dir(prefix)?;protected_dir(&prefix.join("releases"))?;
    let file=regular(&prefix.join(OWNER),4096)?;let m=file.metadata()?;
    if m.uid()!=0||m.mode()&0o777!=0o600{return Err(invalid("invalid installation ownership ledger"))}
    let mut data=Vec::new();file.take(4097).read_to_end(&mut data)?;
    let owner:Ownership=serde_json::from_slice(&data).map_err(io::Error::other)?;
    if owner.schema!=1||owner.product!="saker-server"||owner.manager!="standalone"||owner.prefix!=prefix{return Err(invalid("installation ownership mismatch"))}
    Ok(())
}
fn verify_staged(prefix:&Path,sha:&str)->io::Result<PathBuf>{
    if !digest_valid(sha){return Err(invalid("invalid release digest"))}
    let release=prefix.join("releases").join(sha);protected_dir(&release)?;
    verify(&release,sha)?;
    for (name,mode) in PAYLOAD.into_iter().chain([(MANIFEST,0o644)]){
        let m=fs::symlink_metadata(release.join(name))?;
        if m.uid()!=0||!m.is_file()||m.mode()&0o7777!=mode||m.nlink()!=1{return Err(invalid("staged payload ownership or mode mismatch"))}
    }
    Ok(release)
}
fn selected(prefix:&Path)->io::Result<Option<String>>{
    let path=prefix.join("current");
    match fs::symlink_metadata(&path){
        Err(e) if e.kind()==io::ErrorKind::NotFound=>Ok(None),
        Err(e)=>Err(e),
        Ok(m)=>{
            if !m.file_type().is_symlink()||m.uid()!=0{return Err(invalid("invalid current release link"))}
            let target=fs::read_link(&path)?;
            let digest=target.strip_prefix("releases").ok().and_then(|p|p.to_str()).filter(|d|digest_valid(d)).ok_or_else(||invalid("invalid current release target"))?;
            verify_staged(prefix,digest)?;
            Ok(Some(digest.to_owned()))
        }
    }
}
fn select_initial(prefix:&Path,sha:&str)->io::Result<()>{
    use std::os::unix::fs::symlink;
    owned(prefix)?;verify_staged(prefix,sha)?;
    // Initial selection only. symlink creation is atomic and no-clobber.
    // A later upgrade requires a separate service health/rollback transaction.
    symlink(Path::new("releases").join(sha),prefix.join("current"))?;
    File::open(prefix)?.sync_all()
}
pub fn cli(args:&[String])->Result<(),Box<dyn std::error::Error>>{
    match args{
        [cmd] if cmd=="inventory"=>println!("{}",serde_json::to_string_pretty(&inventory()?)?),
        [cmd,prefix] if cmd=="init"=>{
            init_prefix(Path::new(prefix))?;
            println!("{}",serde_json::json!({"initialized":true,"prefix":prefix,"service_started":false}));
        },
        [cmd,prefix] if cmd=="status"=>{
            let prefix=Path::new(prefix);owned(prefix)?;
            println!("{}",serde_json::to_string_pretty(&serde_json::json!({"manager":"standalone","prefix":prefix,"selected":selected(prefix)?,"service_status_checked":false}))?);
        },
        [cmd,prefix,sha] if cmd=="select-initial"=>{
            select_initial(Path::new(prefix),sha)?;
            println!("{}",serde_json::json!({"selected":sha,"service_started":false}));
        },
        [cmd,dir,sha] if cmd=="check"||cmd=="plan"=>{
            let root=package_dir(Path::new(dir))?;let manifest=verify(&root,sha)?;
            if cmd=="check"{println!("{}",serde_json::to_string_pretty(&serde_json::json!({"verified":true,"manifest":manifest,"payload_executed":false}))?);}
            else{println!("{}",serde_json::to_string_pretty(&serde_json::json!({"verified":true,"manifest":manifest,"inventory":inventory()?,"release_destination":format!("/opt/saker/releases/{}",sha),"operation":"first_install_plan","applied":false}))?);}
        },
        [cmd,dir,sha,store] if cmd=="stage"=>{
            let root=package_dir(Path::new(dir))?;
            let destination=stage(&root,sha,Path::new(store))?;
            println!("{}",serde_json::to_string_pretty(&serde_json::json!({"staged":true,"destination":destination,"active":false}))?);
        },
        // Build-time only; refuses to overwrite an existing manifest.
        [cmd,dir,id] if cmd=="make-manifest"=>{
            let root=package_dir(Path::new(dir))?;let m=make_manifest(&root,id)?;
            let mut bytes=serde_json::to_vec_pretty(&m)?;bytes.push(b'\n');
            let mut f=OpenOptions::new().write(true).create_new(true).mode(0o644).custom_flags(libc::O_NOFOLLOW).open(root.join(MANIFEST))?;
            f.write_all(&bytes)?;f.sync_all()?;File::open(&root)?.sync_all()?;
            println!("{:x}",Sha256::digest(&bytes));
        },
        _=>return Err(invalid("usage: sakerserver installer inventory | check PACKAGE_DIR SHA256 | plan PACKAGE_DIR SHA256 | stage PACKAGE_DIR SHA256 STORE_DIR | init PREFIX | status PREFIX | select-initial PREFIX SHA256").into())
    }
    Ok(())
}
#[cfg(test)]
mod tests{
    use super::*;
    use std::os::unix::fs::{PermissionsExt,symlink};
    struct Fixture(PathBuf);
    impl Drop for Fixture{fn drop(&mut self){let _=fs::remove_dir_all(&self.0);}}
    fn fixture()->Fixture{
        let mut n=[0u8;16];getrandom::getrandom(&mut n).unwrap();
        let path=std::env::temp_dir().join(format!("saker-installer-{:032x}",u128::from_le_bytes(n)));
        fs::create_dir(&path).unwrap();
        for (name,mode) in PAYLOAD{let p=path.join(name);fs::write(&p,name).unwrap();fs::set_permissions(p,fs::Permissions::from_mode(mode)).unwrap();}
        Fixture(path)
    }
    fn publish(root:&Path,m:&Manifest)->String{let data=serde_json::to_vec(m).unwrap();fs::write(root.join(MANIFEST),&data).unwrap();format!("{:x}",Sha256::digest(data))}
    #[test]fn package_verification_and_tamper(){
        let f=fixture();let root=&f.0;
        let m=make_manifest(root,"dev-123").unwrap();let sha=publish(root,&m);
        assert!(verify(root,&sha).is_ok());assert!(verify(root,&"0".repeat(64)).is_err());
        fs::write(root.join("php.ini"),"changed").unwrap();assert!(verify(root,&sha).is_err());
    }
    #[test]fn refuses_unknown_paths_and_symlinks(){
        let f=fixture();let root=&f.0;
        let mut m=make_manifest(root,"dev-123").unwrap();
        let entry=m.files.remove("php.ini").unwrap();m.files.insert("../outside".into(),entry);
        let sha=publish(root,&m);assert!(verify(root,&sha).is_err());
        fs::remove_file(root.join("php.ini")).unwrap();symlink("phrunner",root.join("php.ini")).unwrap();assert!(make_manifest(root,"dev").is_err());
        assert!(make_manifest(root,"../bad").is_err());
    }
    #[test]fn collision_dangling_symlink(){
        let f=fixture();let p=f.0.join("sakerserver");fs::remove_file(&p).unwrap();symlink("missing",&p).unwrap();
        assert_eq!(presence(&p).unwrap()["occupied"],true);assert_eq!(presence(&p).unwrap()["kind"],"symlink");
    }
}
