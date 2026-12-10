//! Administrator-owned response policies. No arbitrary framing or identity headers.
use axum::{body::Body,http::{header,HeaderName,HeaderValue,StatusCode,Response}};
use serde::Deserialize;
use std::{collections::{BTreeMap,HashSet},path::{Path,PathBuf}};
#[derive(Default,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub struct Config{
    headers:BTreeMap<String,String>,
    routes:Vec<Route>,
    errors:BTreeMap<String,PathBuf>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Route{prefix:String,headers:BTreeMap<String,String>}
type Headers=Vec<(HeaderName,HeaderValue)>;
pub struct Policy{headers:Headers,routes:Vec<(String,Headers)>,errors:BTreeMap<u16,Vec<u8>>}
#[derive(Clone,Copy)]
pub struct ApplicationResponse;
fn valid_prefix(p:&str)->bool{
    p.len()<=512&&p.ends_with('/')&&p.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'/'|b'_'|b'-'))&&crate::routing::normalize(p).as_deref()==Some(p)
}
fn compile_headers(map:BTreeMap<String,String>)->Result<Headers,&'static str>{
    if map.len()>32{return Err("too many custom response headers")}
    let mut result=Vec::new();let mut seen=HashSet::new();
    for (name,value) in map{
        let name=HeaderName::from_bytes(name.as_bytes()).map_err(|_|"invalid custom response header")?;
        if !seen.insert(name.clone())||value.len()>4096{return Err("invalid or duplicate custom response header")}
        let allowed=match name.as_str(){
            "content-security-policy"|"content-security-policy-report-only"|"referrer-policy"|"permissions-policy"|"x-frame-options"|"x-content-type-options"|
            "strict-transport-security"|"cross-origin-opener-policy"|"cross-origin-resource-policy"|"cross-origin-embedder-policy"|
            "access-control-allow-origin"|"access-control-allow-methods"|"access-control-allow-headers"|"access-control-expose-headers"|"access-control-max-age"=>true,
            "cache-control"=>matches!(value.as_str(),"no-store"|"private, no-store"),
            _=>false
        };
        if !allowed{return Err("reserved or unsupported custom response header")}
        if name==header::ACCESS_CONTROL_ALLOW_ORIGIN{
            if value!="*"{
                let uri:value_origin::Origin=value.parse().map_err(|_|"invalid CORS origin")?;
                let _=uri;
            }
        }
        if name==header::X_CONTENT_TYPE_OPTIONS&&value!="nosniff"{return Err("custom nosniff cannot be weakened")}
        let value=HeaderValue::from_str(&value).map_err(|_|"invalid custom response header value")?;
        result.push((name,value));
    }
    Ok(result)
}
mod value_origin{
    pub struct Origin;
    impl std::str::FromStr for Origin{
        type Err=();
        fn from_str(s:&str)->Result<Self,()>{
            if s.len()>512||s.contains('@'){return Err(())}
            let uri:sup::Uri=s.parse().map_err(|_|())?;
            if !matches!(uri.scheme_str(),Some("http"|"https"))||uri.authority().is_none()||uri.path_and_query().is_some_and(|p|p.as_str()!="/")||s.ends_with('/')||s.contains('?')||s.contains('#'){return Err(())}
            Ok(Self)
        }
    }
    mod sup{pub use axum::http::Uri;}
}
impl Config{
    pub fn compile(self,base:&Path,app:&Path)->Result<Option<Policy>,Box<dyn std::error::Error>>{
        if self.routes.len()>32||self.errors.len()>16{return Err("too many response routes or error pages".into())}
        let headers=compile_headers(self.headers)?;
        let mut routes=Vec::new();let mut seen=HashSet::new();
        for r in self.routes{
            if !valid_prefix(&r.prefix)||!seen.insert(r.prefix.clone()){return Err("invalid or duplicate response route prefix".into())}
            routes.push((r.prefix,compile_headers(r.headers)?))
        }
        routes.sort_by_key(|r|r.0.len());
        let mut errors=BTreeMap::new();
        for (status,file) in self.errors{
            let code=status.parse::<u16>().map_err(|_|"invalid error status")?;
            if !matches!(code,403|404|405|406|413|429|500|502|503|504)||status!=code.to_string(){return Err("unsupported custom error status".into())}
            let path=std::fs::canonicalize(base.join(file))?;
            if path.starts_with(app){return Err("custom error page must be outside application root".into())}
            use std::os::unix::fs::{MetadataExt,OpenOptionsExt};
            use std::io::Read;
            let mut file=std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(path)?;
            let meta=file.metadata()?;
            if !meta.is_file()||meta.len()==0||meta.len()>65536||meta.mode()&0o022!=0||
                (meta.uid()!=0&&meta.uid()!=unsafe{libc::geteuid()}){return Err("error page must be protected regular administrator file <=64 KiB".into())}
            let mut data=Vec::new();(&mut file).take(65537).read_to_end(&mut data)?;
            if data.len()>65536||data.is_empty()||std::str::from_utf8(&data).is_err(){return Err("invalid custom UTF-8 HTML error page".into())}
            errors.insert(code,data);
        }
        if headers.is_empty()&&routes.is_empty()&&errors.is_empty(){return Ok(None)}
        Ok(Some(Policy{headers,routes,errors}))
    }
}
impl Policy{
    pub fn apply(&self,path:&str,tls:bool,head:bool,response:&mut Response<Body>){
        // Application body/status, conditional and range metadata are not
        // replaced. Error templates are preloaded and never execute PHP.
        if response.extensions().get::<ApplicationResponse>().is_none(){
            if let Some(data)=self.errors.get(&response.status().as_u16()){
                *response.body_mut()=if head{Body::empty()}else{Body::from(data.clone())};
                response.extensions_mut().insert(crate::error_pages::CustomError);
                let h=response.headers_mut();
                for n in [header::CONTENT_ENCODING,header::CONTENT_RANGE,header::ETAG,header::LAST_MODIFIED,header::EXPIRES,header::ACCEPT_RANGES]{h.remove(n);}
                h.insert(header::CONTENT_TYPE,HeaderValue::from_static("text/html; charset=utf-8"));
                h.insert(header::CONTENT_LENGTH,HeaderValue::from_str(&data.len().to_string()).unwrap());
                h.insert(header::CACHE_CONTROL,HeaderValue::from_static("no-store"));
                h.insert(header::X_CONTENT_TYPE_OPTIONS,HeaderValue::from_static("nosniff"));
                h.insert(header::CONTENT_SECURITY_POLICY,HeaderValue::from_static("default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"));
            }
        }
        self.set(&self.headers,tls,response);
        for (prefix,headers) in &self.routes{
            if path.starts_with(prefix){self.set(headers,tls,response)}
        }
        // Never weaken an existing no-store response or reveal cached
        // application responses to shared caches with custom directives.
        if response.status().is_client_error()||response.status().is_server_error(){
            response.headers_mut().insert(header::CACHE_CONTROL,HeaderValue::from_static("no-store"));
        }
    }
    fn set(&self,headers:&Headers,tls:bool,response:&mut Response<Body>){
        for (name,value) in headers{
            if name==header::STRICT_TRANSPORT_SECURITY&&!tls{continue}
            if name==header::CACHE_CONTROL&&response.headers().get_all(header::CACHE_CONTROL).iter().any(|v|v.to_str().map_or(true,|v|v.split(',').any(|p|p.trim().eq_ignore_ascii_case("no-store")))){continue}
            // Existing application CORS credential policy may not be widened.
            if name==header::ACCESS_CONTROL_ALLOW_ORIGIN&&response.headers().contains_key(header::ACCESS_CONTROL_ALLOW_CREDENTIALS){continue}
            response.headers_mut().insert(name.clone(),value.clone());
        }
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn restricted_headers(){
        for (name,v) in [("content-length","1"),("connection","close"),("set-cookie","x=y"),("cache-control","public"),("x-content-type-options","off"),("access-control-allow-origin","https://a.test/secret"),("content-security-policy","a\r\nb")]{
            assert!(compile_headers(BTreeMap::from([(name.into(),v.into())])).is_err(),"{name}")
        }
        assert!(compile_headers(BTreeMap::from([("access-control-allow-origin".into(),"https://a.test".into())])).is_ok());
    }
}
