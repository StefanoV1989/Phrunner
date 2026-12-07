//! Restricted portable INI grammar shared by management planner and native probe.
use std::collections::BTreeMap;
type Result<T> = std::result::Result<T,Box<dyn std::error::Error>>;
pub type Ini = BTreeMap<String,String>;
pub fn key_ok(s:&str)->bool{
    !s.is_empty()&&s.len()<=128&&s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'_'|b'.'|b'-'))
}
// Deliberately restricted flat PHP INI dialect. No variables, expressions,
// per-host/path sections, duplicate keys, multiline or ambiguous inline comments.
pub fn parse(s:&str)->Result<Ini>{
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
// Normalize the unquoted reserved INI literals that PHP itself parses.
// Boolean registry representation for the two reviewed portable flags is
// handled by the existing native matcher (empty string or zero is false).
pub fn policy_value(k:&str,v:&str)->String{
    match v.to_ascii_lowercase().as_str(){
        "on"|"yes"|"true"=>"1".into(),
        "off"|"no"|"false"|"none"|"null" if matches!(k,"display_errors"|"log_errors")=>"0".into(),
        "off"|"no"|"false"|"none"|"null"=>String::new(),
        _=>v.to_owned(),
    }
}
pub fn portable(k:&str)->bool{
    matches!(k,"memory_limit"|"max_execution_time"|"max_input_time"|"max_input_vars"|
        "post_max_size"|"upload_max_filesize"|"max_file_uploads"|"date.timezone"|
        "precision"|"serialize_precision"|"display_errors"|"log_errors")
}
pub fn valid(k:&str,v:&str)->bool{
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
