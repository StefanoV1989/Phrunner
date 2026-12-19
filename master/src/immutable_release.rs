//! Strict immutable managed K128 release admission. This runs only at
//! candidate preparation, not on HTTP requests or normal Classic deployment.
use std::{fs,io,path::Path,os::unix::fs::MetadataExt};
fn invalid(s:&str)->io::Error{io::Error::other(s)}
pub fn validate(config:&Path,worker:&toml::Value)->io::Result<()>{
    let app=worker.get("application").and_then(toml::Value::as_table).ok_or_else(||invalid("missing application"))?;
    let php=worker.get("php").and_then(toml::Value::as_table).ok_or_else(||invalid("missing PHP configuration"))?;
    if php.get("persistent").and_then(toml::Value::as_bool)!=Some(true)||
        php.get("persistent_auto").and_then(toml::Value::as_bool)==Some(true)||
        php.contains_key("persistent_bootstrap")||
        php.get("application_roots").and_then(toml::Value::as_table).is_some_and(|t|!t.is_empty()){
        return Err(invalid("K128 release needs one explicit native persistent application"))
    }
    let settings=php.get("isekai").and_then(toml::Value::as_table).ok_or_else(||invalid("K128 release requires explicit prewarm"))?;
    if settings.get("count").and_then(toml::Value::as_integer)!=Some(32)||
       settings.get("prewarm").and_then(toml::Value::as_integer)!=Some(32){
        return Err(invalid("K128 release requires count=32 and prewarm=32"))
    }
    let dir=config.parent().ok_or_else(||invalid("missing revision directory"))?;
    let root=dir.join(app.get("root").and_then(toml::Value::as_str).ok_or_else(||invalid("missing application root"))?);
    if fs::canonicalize(&root)?!=root{return Err(invalid("K128 root must be canonical and immutable"))}
    crate::observer::check_dir(&root)?;
    if app.get("observer_root").and_then(toml::Value::as_str).is_some_and(|p|dir.join(p)!=root){
        return Err(invalid("K128 managed release cannot reference external mutable observer roots"))
    }
    // No tenant can alter any directory traversed by this privileged check:
    // every ancestor and each entry is root-owned and non-writable by others.
    // Reject symlinks, hard links, special files and mount crossings.
    let dev=fs::metadata(&root)?.dev();
    let mut stack=vec![(root.clone(),0usize)];
    let mut count=0usize;
    while let Some((path,depth))=stack.pop(){
        if depth>64{return Err(invalid("K128 release exceeds directory depth limit"))}
        let d=fs::File::open(&path)?;
        let settings=crate::observer_scope::settings(&d)?;
        if depth==0 {
            if settings.isekai!=Some(true)||!settings.extra.is_empty(){return Err(invalid("K128 root needs Madosho isekai=true without external extra files"))}
        }else if settings.isekai.is_some(){
            return Err(invalid("K128 managed revision must not contain independent application boundaries"))
        }
        for item in fs::read_dir(&path)?{
            let item=item?;count+=1;
            if count>100_000{return Err(invalid("K128 release entry limit exceeded"))}
            let name=item.path();let md=fs::symlink_metadata(&name)?;
            if md.uid()!=0||md.mode()&0o6022!=0||md.dev()!=dev||
                (!md.is_dir()&&(!md.is_file()||md.nlink()!=1)){
                return Err(invalid("K128 release contains mutable or unsupported entry"))
            }
            if md.is_dir(){stack.push((name,depth+1));}
        }
    }
    Ok(())
}
