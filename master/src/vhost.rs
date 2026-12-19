//! Administrator-managed Apache-style site inventory. The active master
//! consumes a single immutable-at-read config, so TLS and management receipts
//! bind the exact same bytes as the listener; no includes on the request path.
use sha2::{Digest,Sha256};
use std::{collections::BTreeSet,fs::{self,File,OpenOptions},io::{self,Read,Write},os::{fd::AsRawFd,unix::fs::{MetadataExt,OpenOptionsExt,DirBuilderExt,symlink}},path::{Path,PathBuf}};
type Result<T>=std::result::Result<T,Box<dyn std::error::Error>>;
const MAX:u64=1024*1024;
fn err(s:&str)->io::Error{io::Error::other(s)}
fn digest(s:&[u8])->String{format!("{:x}",Sha256::digest(s))}
fn hex(s:&str)->bool{s.len()==64&&s.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))}
fn name(s:&str)->bool{s.len()>5&&s.len()<=128&&s.ends_with(".toml")&&!s.starts_with('.')&&s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'-'|b'_'|b'.'))}
fn dir(p:&Path)->Result<()> {crate::observer::check_dir(p)?;Ok(())}
fn private(m:&fs::Metadata)->bool{m.is_file()&&m.uid()==0&&m.mode()&0o6077==0&&m.nlink()==1}
fn read(p:&Path)->Result<Vec<u8>>{
    dir(p.parent().ok_or("missing configuration parent")?)?;
    let mut f=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK|libc::O_CLOEXEC).open(p)?;
    let m=f.metadata()?;
    if !private(&m)||m.len()>MAX{return Err(err("configuration must be private, bounded, root owned and single link").into())}
    let mut bytes=Vec::new();(&mut f).take(MAX+1).read_to_end(&mut bytes)?;
    let n=fs::symlink_metadata(p)?;
    if !private(&n)||m.dev()!=n.dev()||m.ino()!=n.ino()||m.len()!=n.len()||m.mtime()!=n.mtime()||m.mtime_nsec()!=n.mtime_nsec()||m.ctime()!=n.ctime()||m.ctime_nsec()!=n.ctime_nsec()||bytes.len() as u64!=m.len(){return Err(err("configuration changed while reading").into())}
    Ok(bytes)
}
fn parse(bytes:&[u8])->Result<toml::Table>{Ok(std::str::from_utf8(bytes)?.parse::<toml::Table>()?)}
fn mkdir(p:&Path)->Result<()>{
    match fs::DirBuilder::new().mode(0o700).create(p){
        Ok(())=>File::open(p.parent().ok_or("missing directory parent")?)?.sync_all()?,
        Err(e) if e.kind()==io::ErrorKind::AlreadyExists=>{},
        Err(e)=>return Err(e.into()),
    }
    dir(p)
}
fn lock(root:&Path)->Result<File>{
    let p=root.join(".vhost.lock");
    let f=OpenOptions::new().read(true).write(true).create(true).mode(0o600).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK|libc::O_CLOEXEC).open(p)?;
    if !private(&f.metadata()?){return Err(err("invalid vhost lock").into())}
    if unsafe{libc::flock(f.as_raw_fd(),libc::LOCK_EX|libc::LOCK_NB)}!=0{return Err(io::Error::last_os_error().into())}
    Ok(f)
}
fn link_target(n:&str)->PathBuf{Path::new("../sites-available").join(n)}
fn available(root:&Path,n:&str)->Result<toml::Table>{
    if !name(n){return Err(err("expected a simple .toml site name").into())}
    let t=parse(&read(&root.join("sites-available").join(n))?)?;
    // A fragment is a Site table, not a second master config or a list.
    if !t.get("hosts").is_some_and(toml::Value::is_array){return Err(err("site fragment requires hosts").into())}
    Ok(t)
}
fn enabled(root:&Path)->Result<Vec<String>>{
    let d=root.join("sites-enabled");dir(&d)?;dir(&root.join("sites-available"))?;
    let mut names=BTreeSet::new();
    for entry in fs::read_dir(&d)?{
        let e=entry?;let n=e.file_name().into_string().map_err(|_|err("invalid enabled name"))?;
        let m=fs::symlink_metadata(e.path())?;
        if !name(&n)||m.uid()!=0||!m.file_type().is_symlink()||fs::read_link(e.path())?!=link_target(&n){return Err(err("only exact administrator-owned sites-available links are allowed").into())}
        names.insert(n);if names.len()>64{return Err(err("too many enabled sites").into())}
    }
    Ok(names.into_iter().collect())
}
fn render(root:&Path)->Result<Vec<u8>>{
    let mut t=parse(&read(&root.join("master.template.toml"))?)?;
    if t.contains_key("sites"){return Err(err("master template must not contain inline sites").into())}
    let sites=enabled(root)?.iter().map(|n|available(root,n).map(toml::Value::Table)).collect::<Result<Vec<_>>>()?;
    t.insert("sites".into(),toml::Value::Array(sites));
    let bytes=toml::to_string(&t)?.into_bytes();
    if bytes.len() as u64>MAX{return Err(err("rendered master exceeds size limit").into())}
    crate::supervisor::validate_vhost_candidate(std::str::from_utf8(&bytes)?,root)?;
    Ok(bytes)
}
fn current(path:&Path)->Result<Option<Vec<u8>>>{
    match fs::symlink_metadata(path){Ok(_)=>Ok(Some(read(path)?)),Err(e) if e.kind()==io::ErrorKind::NotFound=>Ok(None),Err(e)=>Err(e.into())}
}
fn publish_file(path:&Path,bytes:&[u8],replace:bool)->Result<()>{
    let parent=path.parent().ok_or("missing publish parent")?;
    let mut nonce=[0u8;16];getrandom::getrandom(&mut nonce).map_err(|_|err("nonce unavailable"))?;
    let tmp=parent.join(format!(".vhost-{:032x}",u128::from_le_bytes(nonce)));
    let mut f=OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&tmp)?;
    let result=(||->Result<()>{
        f.write_all(bytes)?;f.sync_all()?;
        if replace{fs::rename(&tmp,path)?;}else{
            // Atomically refuse existing destinations, including dangling links.
            let src=std::ffi::CString::new(tmp.as_os_str().as_encoded_bytes())?;
            let dst=std::ffi::CString::new(path.as_os_str().as_encoded_bytes())?;
            if unsafe{libc::syscall(libc::SYS_renameat2,libc::AT_FDCWD,src.as_ptr(),libc::AT_FDCWD,dst.as_ptr(),libc::RENAME_NOREPLACE)}!=0{return Err(io::Error::last_os_error().into())}
        }
        File::open(parent)?.sync_all()?;Ok(())
    })();
    if result.is_err(){let _=fs::remove_file(&tmp);}
    result
}
fn publish(root:&Path,bytes:&[u8],expect:&str)->Result<()>{
    let active=root.join("master.toml");let old=current(&active)?;
    let actual=old.as_ref().map(|s|digest(s)).unwrap_or_else(||"absent".into());
    if expect!=actual{return Err(err("active master digest changed; inspect before retry").into())}
    let next=digest(bytes);
    if next==actual{println!("unchanged sha256={next}");return Ok(())}
    if let Some(old)=old.as_ref(){
        let backup=root.join(format!("master.backup-{actual}.toml"));
        match current(&backup)?{
            Some(b) if b==*old=>{},
            Some(_)=>return Err(err("backup digest collision").into()),
            None=>publish_file(&backup,old,false)?,
        }
    }
    if current(&active)?!=old{return Err(err("active master changed during publication").into())}
    publish_file(&active,bytes,old.is_some())?;
    println!("published sha256={next} previous={actual}; restart required; not live activation");
    Ok(())
}
pub fn cli(args:&[String])->Result<()>{
    let [cmd,root,rest @ ..]=args else{return Err(err("usage: tensekai vhost init|enable|disable|list|check|publish|restore CONFIG_DIR [ARG...]").into())};
    if unsafe{libc::geteuid()}!=0{return Err(err("vhost administration requires root").into())}
    let root=Path::new(root);
    if !root.is_absolute()||fs::canonicalize(root)?!=root{return Err(err("configuration directory must be canonical and absolute").into())}
    dir(root)?;let _lock=lock(root)?;
    match (cmd.as_str(),rest){
        ("init",[])=>{mkdir(&root.join("sites-available"))?;mkdir(&root.join("sites-enabled"))?;},
        ("enable",[n])=>{dir(&root.join("sites-enabled"))?;available(root,n)?;symlink(link_target(n),root.join("sites-enabled").join(n))?;File::open(root.join("sites-enabled"))?.sync_all()?;},
        ("disable",[n])=>{if !enabled(root)?.contains(n){return Err(err("site is not enabled").into())}fs::remove_file(root.join("sites-enabled").join(n))?;File::open(root.join("sites-enabled"))?.sync_all()?;},
        ("list",[])=>{for n in enabled(root)?{println!("{n}");}},
        ("check",[])=>{let b=render(root)?;let old=current(&root.join("master.toml"))?;println!("candidate sha256={} active={}",digest(&b),old.map(|s|digest(&s)).unwrap_or_else(||"absent".into()));},
        ("publish",[expect])=>{let b=render(root)?;publish(root,&b,expect)?;},
        ("restore",[expect,backup]) if hex(backup)=>{let b=read(&root.join(format!("master.backup-{backup}.toml")))?;if digest(&b)!=*backup{return Err(err("backup digest mismatch").into())}crate::supervisor::validate_vhost_candidate(std::str::from_utf8(&b)?,root)?;publish(root,&b,expect)?;},
        _=>return Err(err("invalid vhost command or arguments").into()),
    }
    Ok(())
}
