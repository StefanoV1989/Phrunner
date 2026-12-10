//! Weak referer-based hotlink policy. Not authentication or confidentiality.
use axum::http::{header,HeaderMap,Uri};
use serde::Deserialize;
use std::collections::HashSet;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config{prefixes:Vec<String>,allowed_hosts:Vec<String>,#[serde(default)]allow_missing:bool}
pub struct Policy{prefixes:Vec<String>,allowed_hosts:HashSet<String>,allow_missing:bool}
impl Config{
    pub fn compile(self)->Result<Policy,&'static str>{
        let mut seen=HashSet::new();
        if self.prefixes.is_empty()||self.prefixes.len()>32||self.prefixes.iter().any(|p|p.len()>512||!p.ends_with('/')||!p.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'/'|b'_'|b'-'))||crate::routing::normalize(p).as_deref()!=Some(p.as_str())||!seen.insert(p)){
            return Err("invalid hotlink prefixes")
        }
        if self.allowed_hosts.is_empty()||self.allowed_hosts.len()>128{return Err("invalid hotlink host count")}
        let mut hosts=HashSet::new();
        for h in self.allowed_hosts{
            let h=h.to_ascii_lowercase();
            if h.len()>253||!h.split('.').all(|p|!p.is_empty()&&p.len()<=63&&!p.starts_with('-')&&!p.ends_with('-')&&p.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'-'))||!hosts.insert(h){return Err("invalid or duplicate hotlink host")}
        }
        Ok(Policy{prefixes:self.prefixes,allowed_hosts:hosts,allow_missing:self.allow_missing})
    }
}
#[derive(Clone,Copy)]
pub struct Restricted;
impl Policy{
    pub fn matches(&self,path:&str)->bool{self.prefixes.iter().any(|p|path.starts_with(p))}
    pub fn permits(&self,path:&str,headers:&HeaderMap)->bool{
        if !self.matches(path){return true}
        if headers.get_all(header::CONNECTION).iter().any(|v|v.to_str().map_or(true,|s|s.split(',').any(|n|n.trim().eq_ignore_ascii_case("referer")))){return false}
        let mut values=headers.get_all(header::REFERER).iter();
        let Some(value)=values.next()else{return self.allow_missing};
        if values.next().is_some()||value.as_bytes().len()>2048{return false}
        let Some(uri)=value.to_str().ok().filter(|s|!s.contains('@')).and_then(|s|s.parse::<Uri>().ok())else{return false};
        if !matches!(uri.scheme_str(),Some("http"|"https")){return false}
        uri.host().is_some_and(|h|self.allowed_hosts.contains(&h.to_ascii_lowercase()))
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn exact_host(){
        let p=Config{prefixes:vec!["/assets/".into()],allowed_hosts:vec!["example.test".into()],allow_missing:false}.compile().unwrap();
        let mut h=HeaderMap::new();
        assert!(p.permits("/other/a",&h));assert!(!p.permits("/assets/a",&h));
        for (v,expected) in [("https://example.test/a",true),("https://example.test:443/a",true),("https://example.test.evil.test/a",false),("https://example.test@evil.test/a",false),("http://evil.test/example.test",false),("/relative",false)]{
            h.insert(header::REFERER,v.parse().unwrap());assert_eq!(p.permits("/assets/a",&h),expected);
        }
    }
}
