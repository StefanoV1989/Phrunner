//! Offline PHP INI migration planner. Never executes PHP or changes active files.
use serde::Serialize;
use std::{collections::{BTreeMap,BTreeSet},fs::{self,File,OpenOptions},io::{Read,Write},os::unix::fs::OpenOptionsExt,path::Path};
type Result<T> = std::result::Result<T,Box<dyn std::error::Error>>;
type Ini = BTreeMap<String,String>;

fn read(path:&Path)->Result<String>{
    let mut f=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path)?;
    if !f.metadata()?.is_file(){return Err("INI input must be a regular file".into())}
    let mut bytes=Vec::new();
    (&mut f).take(1024*1024+1).read_to_end(&mut bytes)?;
    if bytes.len()>1024*1024{return Err("INI input exceeds size limit".into())}
    Ok(String::from_utf8(bytes)?)
}
fn key_ok(s:&str)->bool{
    !s.is_empty()&&s.len()<=128&&s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'_'|b'.'|b'-'))
}
// Deliberately restricted flat PHP INI dialect. No variables, expressions,
// per-host/path sections, duplicate keys, multiline or ambiguous inline comments.
fn parse(s:&str)->Result<Ini>{
    let mut out=Ini::new();
    for (i,line) in s.lines().enumerate(){
        let line=line.trim();
        if line.is_empty()||line.starts_with(';'){continue}
        if let Some(section)=line.strip_prefix('[').and_then(|s|s.strip_suffix(']')){
            if key_ok(section){continue}
            return Err(format!("unsupported INI section at line {}",i+1).into())
        }
        let (k,v)=line.split_once('=').ok_or_else(||format!("invalid INI assignment at line {}",i+1))?;
        let (k,v)=(k.trim(),v.trim());
        if !key_ok(k)||v.len()>4096||!v.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b' '|b'_'|b'.'|b'-'|b'+'|b'/'|b':'|b','|b'@')){
            return Err(format!("unsupported INI key or value at line {}",i+1).into())
        }
        if out.insert(k.to_owned(),v.to_owned()).is_some(){return Err(format!("duplicate INI directive at line {}",i+1).into())}
        if out.len()>4096{return Err("too many INI directives".into())}
    }
    Ok(out)
}
fn catalog(s:&str)->Result<BTreeSet<String>>{
    let mut out=BTreeSet::new();
    for k in s.lines().map(str::trim).filter(|k|!k.is_empty()){
        if !key_ok(k)||!out.insert(k.to_owned())||out.len()>8192{return Err("invalid target directive inventory".into())}
    }
    if out.is_empty(){return Err("empty target directive inventory".into())}
    Ok(out)
}
// Conservative initial allowlist: not a delegated permissions policy.
// Unreviewed settings, even if supported by PHP, require administrator review.
fn portable(k:&str)->bool{
    matches!(k,"memory_limit"|"max_execution_time"|"max_input_time"|"max_input_vars"|
        "post_max_size"|"upload_max_filesize"|"max_file_uploads"|"date.timezone"|
        "precision"|"serialize_precision"|"display_errors"|"log_errors")
}
fn valid(k:&str,v:&str)->bool{
    match k{
        "memory_limit"|"post_max_size"|"upload_max_filesize"=>{
            if k=="memory_limit"&&v=="-1"{return true}
            let digits=v.strip_suffix(|c: char| matches!(c,'K'|'k'|'M'|'m'|'G'|'g')).unwrap_or(v);
            !digits.is_empty()&&digits.bytes().all(|b|b.is_ascii_digit())&&digits.parse::<u64>().is_ok_and(|n|n<=i64::MAX as u64/1024/1024/1024)
        },
        "max_execution_time"|"max_input_vars"|"max_file_uploads"=>
            v.bytes().all(|b|b.is_ascii_digit())&&v.parse::<i32>().is_ok(),
        "max_input_time"|"serialize_precision"=>
            v.parse::<i32>().is_ok_and(|n|n>=-1)&&!v.starts_with('+'),
        "precision"=>v.bytes().all(|b|b.is_ascii_digit())&&v.parse::<i32>().is_ok(),
        "date.timezone"=>!v.is_empty()&&v.len()<=128&&v.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'/'|b'_'|b'-'|b'+')),
        "display_errors"|"log_errors"=>matches!(v.to_ascii_lowercase().as_str(),"on"|"off"|"1"|"0"|"true"|"false"),
        _=>false
    }
}
#[derive(Serialize,Debug)]
struct Entry{directive:String,status:&'static str}
#[derive(Serialize,Debug)]
struct Report{schema:u32,mode:String,blocked:bool,candidate_written:bool,entries:Vec<Entry>}
fn plan(mode:&str,old:&Ini,site:&Ini,target:&Ini,inventory:&BTreeSet<String>)->Result<(Report,Ini)>{
    if !matches!(mode,"full"|"overrides"){return Err("mode must be full or overrides".into())}
    let mut result=target.clone();
    let mut report=Report{schema:1,mode:mode.into(),blocked:false,candidate_written:false,entries:Vec::new()};
    let mut customized=BTreeSet::new();
    for (k,v) in site{
        if mode=="full"&&old.get(k)==Some(v){continue}
        customized.insert(k.clone());
        let status=if k=="opcache.consistency_checks"&&!inventory.contains(k){
            "removed-reviewed"
        }else if !portable(k){
            report.blocked=true;"review-required"
        }else if !inventory.contains(k){
            // A portable key disappearing may affect resource/security policy.
            report.blocked=true;"missing-target-directive"
        }else if !valid(k,v){
            report.blocked=true;"invalid-override"
        }else{
            result.insert(k.clone(),v.clone());"preserved"
        };
        report.entries.push(Entry{directive:k.clone(),status});
    }
    // Missing keys in an edited full template are ambiguous: deletion can
    // intentionally revert to compiled defaults. Do not silently guess.
    if mode=="full"{
        for k in old.keys().filter(|k|!site.contains_key(*k)){
            report.blocked=true;customized.insert(k.clone());
            report.entries.push(Entry{directive:k.clone(),status:"missing-source-directive"});
        }
    }
    for k in old.keys().chain(target.keys()).collect::<BTreeSet<_>>(){
        if !customized.contains(k)&&old.get(k)!=target.get(k){
            report.entries.push(Entry{directive:k.clone(),status:"new-default"});
        }
    }
    // Unknown keys in the proposed baseline may be silently ignored by PHP.
    // Native extension loading is a separate managed mechanism.
    for k in target.keys(){
        if !inventory.contains(k)||matches!(k.as_str(),"extension"|"zend_extension"|"extension_dir"){
            report.blocked=true;
            report.entries.push(Entry{directive:k.clone(),status:"target-baseline-review"});
        }
    }
    Ok((report,result))
}
// Keep the source of truth independent of the effective generation.
// Preserve even unreviewed/removed values in the private override archive;
// the migration planner, not capture, decides whether activation is safe.
fn capture(old:&Ini,site:&Ini)->Result<Ini>{
    if old.keys().any(|k|!site.contains_key(k)){
        return Err("edited full template omits an original directive; review deletion before capture".into())
    }
    Ok(site.iter().filter(|(k,v)|old.get(*k)!=Some(*v)).map(|(k,v)|(k.clone(),v.clone())).collect())
}
fn apply_policy(report:&mut Report,ini:&mut Ini,policy:&Ini,inventory:&BTreeSet<String>){
    // Trusted administrator policy only. A conflict is not silently resolved.
    for (k,v) in policy{
        let explicit=report.entries.iter().any(|e|e.directive==*k && e.status=="preserved");
        let status=if !inventory.contains(k)||matches!(k.as_str(),"extension"|"zend_extension"|"extension_dir")||
            (portable(k)&&!valid(k,v)){
            report.blocked=true;"invalid-locked-policy"
        }else if explicit&&ini.get(k)!=Some(v){
            report.blocked=true;"locked-policy-conflict"
        }else{
            ini.insert(k.clone(),v.clone());"locked-policy"
        };
        report.entries.push(Entry{directive:k.clone(),status});
    }
}
fn write_candidate(path:&Path,ini:&Ini)->Result<()>{
    // Trusted administrator-owned destination directory. Publish a complete
    // private file via an exclusive hard link; never overwrite a destination.
    let parent=path.parent().filter(|p|!p.as_os_str().is_empty()).unwrap_or(Path::new("."));
    if path.file_name().is_none(){return Err("missing output filename".into())}
    let mut temp=None;
    for n in 0..128{
        let name=parent.join(format!(".saker-ini-{}-{n}.tmp",std::process::id()));
        match OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&name){
            Ok(f)=>{temp=Some((name,f));break},
            Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>continue,
            Err(e)=>return Err(e.into())
        }
    }
    let (name,mut f)=temp.ok_or("cannot allocate private INI staging file")?;
    let result=(||->Result<()>{
        writeln!(f,"; SakerPHP private INI. Review before activation.\n[PHP]")?;
        for (k,v) in ini{writeln!(f,"{k}={v}")?;}
        f.sync_all()?;
        fs::hard_link(&name,path)?;
        Ok(())
    })();
    drop(f);
    let cleanup=fs::remove_file(&name);
    if result.is_ok(){
        // Output is already complete if directory sync/cleanup later fails.
        cleanup?;
        File::open(parent)?.sync_all()?;
    }
    result
}
pub fn capture_run(args:&[String])->Result<()>{
    if args.len()!=3{return Err("usage: saker-master php-config-capture OLD_DEFAULTS EDITED_INI NEW_OVERRIDES".into())}
    let old=parse(&read(Path::new(&args[0]))?)?;
    let site=parse(&read(Path::new(&args[1]))?)?;
    let overrides=capture(&old,&site)?;
    write_candidate(Path::new(&args[2]),&overrides)?;
    println!("schema = 1\ncaptured_directives = {}",overrides.len());
    Ok(())
}
pub fn run(args:&[String])->Result<()>{
    if args.len()!=6&&!(args.len()==8&&args[6]=="--locked-policy"){
        return Err("usage: saker-master php-config-plan full|overrides OLD_DEFAULTS SITE_INI TARGET_DEFAULTS TARGET_INVENTORY NEW_CANDIDATE [--locked-policy ADMIN_INI]".into())
    }
    let old=parse(&read(Path::new(&args[1]))?)?;
    let site=parse(&read(Path::new(&args[2]))?)?;
    let target=parse(&read(Path::new(&args[3]))?)?;
    let inventory=catalog(&read(Path::new(&args[4]))?)?;
    let (mut report,mut ini)=plan(&args[0],&old,&site,&target,&inventory)?;
    if args.len()==8{
        let policy=parse(&read(Path::new(&args[7]))?)?;
        apply_policy(&mut report,&mut ini,&policy,&inventory);
    }
    if !report.blocked{
        write_candidate(Path::new(&args[5]),&ini)?;
        report.candidate_written=true;
    }
    // Report contains directive names and classifications only, never values.
    print!("{}",toml::to_string(&report)?);
    if report.blocked{return Err("PHP configuration migration requires review".into())}
    Ok(())
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn full_and_explicit_override_semantics(){
        let old=parse("memory_limit=128M\nprecision=14").unwrap();
        let target=parse("memory_limit=256M\nprecision=15").unwrap();
        let inv=catalog("memory_limit\nprecision").unwrap();
        let site=parse("memory_limit=128M\nprecision=12").unwrap();
        let (r,p)=plan("full",&old,&site,&target,&inv).unwrap();
        assert!(!r.blocked);assert_eq!(p["memory_limit"],"256M");assert_eq!(p["precision"],"12");
        let (r,p)=plan("overrides",&old,&site,&target,&inv).unwrap();
        assert!(!r.blocked);assert_eq!(p["memory_limit"],"128M");
    }
    #[test]
    fn rejects_ambiguous_or_unsafe(){
        for s in ["[PATH=/foo]\nmemory_limit=1M","precision=1\nprecision=2","precision=\u{24}{USER}","precision=1 ; comment","precision=\"1\""]{assert!(parse(s).is_err());}
        let empty=Ini::new();let inv=catalog("memory_limit\nextension_dir").unwrap();
        for s in ["memory_limit=invalid","extension_dir=/tmp","disable_functions=exec","unknown=1"]{
            let (r,_)=plan("overrides",&empty,&parse(s).unwrap(),&empty,&inv).unwrap();
            assert!(r.blocked);
        }
    }
}
