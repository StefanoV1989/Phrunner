//! SakerFile v0 experimental compiler/evaluator. No filesystem or HTTP I/O here.
//! Only single-pass terminal Deny, Rewrite and local Redirect are supported.
//! Runtime activation, conditions and reload are deliberately separate.
use regex::{Regex,RegexBuilder,Captures};
use crate::routing;
const MAX_FILE:usize=16*1024;
const MAX_RULES:usize=64;
const MAX_OUTPUT:usize=8192;
#[derive(Debug,PartialEq,Eq)]
pub struct Diagnostic{pub line:usize,pub code:&'static str}
type Result<T>=std::result::Result<T,Diagnostic>;
fn err(line:usize,code:&'static str)->Diagnostic{Diagnostic{line,code}}
#[derive(Debug,PartialEq,Eq)]
pub enum Decision{
    Pass,
    Deny,
    Rewrite{path:String,query:Option<String>},
    Redirect{location:String,status:u16},
}
#[derive(Clone,Copy)]
enum Kind{Deny,Rewrite,Redirect}
#[derive(Default)]
struct Flags{nc:bool,qsa:bool,qsd:bool,terminal:bool,status:Option<u16>}
enum Piece{Literal(String),Capture(usize)}
struct Target{path:Vec<Piece>,query:Option<Vec<Piece>>}
struct Rule{kind:Kind,pattern:Regex,target:Option<Target>,flags:Flags}
pub struct Policy{rules:Vec<Rule>}
fn tokens(s:&str,line:usize)->Result<Vec<String>>{
    let mut out=Vec::new();
    let mut iter=s.chars().peekable();
    while let Some(c)=iter.next(){
        if c.is_ascii_whitespace(){continue}
        let mut token=String::new();
        if c=='"'{
            let mut closed=false;
            while let Some(c)=iter.next(){
                if c=='"'{closed=true;break}
                if c=='\\'&&iter.peek()==Some(&'"'){iter.next();token.push('"');}
                else{token.push(c);}
            }
            if !closed||iter.peek().is_some_and(|c|!c.is_ascii_whitespace()){return Err(err(line,"E_QUOTE"))}
        }else{
            token.push(c);
            while iter.peek().is_some_and(|c|!c.is_ascii_whitespace()){
                let c=iter.next().unwrap();
                if c=='"'{return Err(err(line,"E_QUOTE"))}
                token.push(c);
            }
        }
        out.push(token);
        if out.len()>4{return Err(err(line,"E_ARGUMENTS"))}
    }
    Ok(out)
}
fn flags(raw:Option<&String>,line:usize)->Result<Flags>{
    let mut f=Flags::default();
    let Some(raw)=raw else{return Ok(f)};
    let list=raw.strip_prefix('[').and_then(|s|s.strip_suffix(']')).ok_or_else(||err(line,"E_FLAGS"))?;
    for flag in list.split(','){
        match flag{
            "NC" if !f.nc=>f.nc=true,
            "QSA" if !f.qsa=>f.qsa=true,
            "QSD" if !f.qsd=>f.qsd=true,
            "L"|"END" if !f.terminal=>f.terminal=true,
            "R=301"|"R=302"|"R=303"|"R=307"|"R=308" if f.status.is_none()=>f.status=flag[2..].parse().ok(),
            _=>return Err(err(line,"E_FLAG")),
        }
    }
    if f.qsa&&f.qsd{return Err(err(line,"E_QUERY_CONFLICT"))}
    Ok(f)
}
fn pieces(s:&str,captures:usize,line:usize)->Result<Vec<Piece>>{
    let mut parts=Vec::new();let mut literal=String::new();let mut chars=s.chars().peekable();
    while let Some(c)=chars.next(){
        if c!='$'{literal.push(c);continue}
        if chars.peek()==Some(&'$'){chars.next();literal.push('$');continue}
        let Some(n)=chars.next().and_then(|c|c.to_digit(10))else{return Err(err(line,"E_CAPTURE"))};
        if n==0||n as usize>=captures||chars.peek().is_some_and(|c|c.is_ascii_digit()){return Err(err(line,"E_CAPTURE"))}
        if !literal.is_empty(){parts.push(Piece::Literal(std::mem::take(&mut literal)));}
        parts.push(Piece::Capture(n as usize));
    }
    if !literal.is_empty(){parts.push(Piece::Literal(literal));}
    Ok(parts)
}
fn target(s:&str,captures:usize,line:usize)->Result<Target>{
    if !s.starts_with('/')||s.starts_with("//")||s.len()>2048||
        s.bytes().any(|b|!(33..=126).contains(&b)||matches!(b,b'\\'|b'#'|b'"')){
        return Err(err(line,"E_TARGET"))
    }
    let (path,query)=s.split_once('?').map_or((s,None),|(p,q)|(p,Some(q)));
    if path.contains('%'){return Err(err(line,"E_TARGET_ENCODING"))}
    let path=pieces(path,captures,line)?;
    // Validate literal shape now; every actual expansion is validated again.
    let sample=path.iter().map(|p|match p{Piece::Literal(v)=>v.as_str(),Piece::Capture(_)=>"x"}).collect::<String>();
    if routing::normalize(&sample).is_none(){return Err(err(line,"E_TARGET_PATH"))}
    Ok(Target{path,query:query.map(|q|pieces(q,captures,line)).transpose()?})
}
fn append_encoded(out:&mut String,s:&str,path:bool){
    const HEX:&[u8]=b"0123456789ABCDEF";
    for b in s.bytes(){
        if b.is_ascii_alphanumeric()||matches!(b,b'-'|b'_'|b'.'|b'~')||(path&&b==b'/'){out.push(b as char);}
        else{out.push('%');out.push(HEX[(b>>4) as usize] as char);out.push(HEX[(b&15) as usize] as char);}
        if out.len()>MAX_OUTPUT{break}
    }
}
fn expand(parts:&[Piece],caps:&Captures<'_>,path:bool)->Option<String>{
    let mut out=String::new();
    for part in parts{
        match part{
            Piece::Literal(s)=>out.push_str(s),
            Piece::Capture(i)=>append_encoded(&mut out,caps.get(*i).map_or("",|m|m.as_str()),path),
        }
        if out.len()>MAX_OUTPUT{return None}
    }
    Some(out)
}
impl Policy{
    pub fn is_empty(&self)->bool{self.rules.is_empty()}
    pub fn compile(source:&str)->Result<Self>{
        if source.len()>MAX_FILE{return Err(err(0,"E_SIZE"))}
        if source.bytes().any(|b|b<32&&!matches!(b,b'\t'|b'\r'|b'\n')||b==127){return Err(err(0,"E_CONTROL"))}
        let mut rules=Vec::new();
        for (i,raw) in source.lines().enumerate(){
            let line=i+1;let raw=raw.trim();
            if raw.is_empty()||raw.starts_with('#'){continue}
            if rules.len()>=MAX_RULES{return Err(err(line,"E_RULE_LIMIT"))}
            let t=tokens(raw,line)?;
            let kind=match t.first().map(String::as_str){
                Some("Deny")=>Kind::Deny,Some("Rewrite")=>Kind::Rewrite,Some("Redirect")=>Kind::Redirect,
                _=>return Err(err(line,"E_DIRECTIVE")),
            };
            let required=if matches!(kind,Kind::Deny){2}else{3};
            if t.len()<required||t.len()>required+1{return Err(err(line,"E_ARGUMENTS"))}
            let f=flags(t.get(required),line)?;
            if matches!(kind,Kind::Deny)&&(f.qsa||f.qsd||f.status.is_some()||f.terminal)||
                matches!(kind,Kind::Rewrite)&&f.status.is_some(){return Err(err(line,"E_FLAG_DIRECTIVE"))}
            if t[1].is_empty()||t[1].len()>1024{return Err(err(line,"E_PATTERN_SIZE"))}
            let pattern=RegexBuilder::new(&t[1]).case_insensitive(f.nc).size_limit(128*1024)
                .dfa_size_limit(128*1024).nest_limit(32).build().map_err(|_|err(line,"E_PATTERN"))?;
            let target=if matches!(kind,Kind::Deny){None}else{Some(target(&t[2],pattern.captures_len(),line)?)};
            rules.push(Rule{kind,pattern,target,flags:f});
        }
        Ok(Self{rules})
    }
    fn denied(&self,path:&str)->bool{
        self.rules.iter().any(|r|matches!(r.kind,Kind::Deny)&&r.pattern.is_match(path))
    }
    // Input path is the original encoded HTTP path; never bypass shared policy.
    // Denies are absolute (including on the output), regardless of rule order.
    pub fn evaluate(&self,raw:&str,query:Option<&str>)->Decision{
        let Some(path)=routing::normalize(raw)else{return Decision::Deny};
        if query.is_some_and(|q|q.len()>MAX_OUTPUT||q.bytes().any(|b|!(33..=126).contains(&b)||b==b'#')){return Decision::Deny}
        if self.denied(&path){return Decision::Deny}
        for rule in &self.rules{
            let Some(target)=&rule.target else{continue};
            let Some(caps)=rule.pattern.captures(&path)else{continue};
            let Some(output)=expand(&target.path,&caps,true)else{return Decision::Deny};
            let Some(normal)=routing::normalize(&output)else{return Decision::Deny};
            if self.denied(&normal){return Decision::Deny}
            let mut q=match &target.query{
                Some(parts)=>match expand(parts,&caps,false){Some(q)=>Some(q),None=>return Decision::Deny},
                None if !rule.flags.qsd=>query.map(str::to_owned),
                None=>None,
            };
            if rule.flags.qsa&&target.query.is_some(){
                if let Some(original)=query.filter(|q|!q.is_empty()){
                    let q=q.get_or_insert_with(String::new);
                    if !q.is_empty(){q.push('&');}q.push_str(original);
                }
            }
            if q.as_ref().is_some_and(|q|q.len()>MAX_OUTPUT){return Decision::Deny}
            if matches!(rule.kind,Kind::Redirect){
                let mut location=output;
                if let Some(q)=q{location.push('?');location.push_str(&q);}
                if location.len()>MAX_OUTPUT{return Decision::Deny}
                return Decision::Redirect{location,status:rule.flags.status.unwrap_or(302)}
            }
            return Decision::Rewrite{path:normal.into_owned(),query:q}
        }
        Decision::Pass
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn rules_and_queries(){
        let p=Policy::compile("Deny ^/private(?:/|$)\nRewrite ^/products/([0-9]+)$ /index.php?id=$1 [L,QSA]\nRedirect ^/old$ /new [R=301,L]").unwrap();
        assert_eq!(p.evaluate("/products/12",Some("lang=it")),Decision::Rewrite{path:"/index.php".into(),query:Some("id=12&lang=it".into())});
        assert_eq!(p.evaluate("/old",Some("a=1")),Decision::Redirect{location:"/new?a=1".into(),status:301});
        assert_eq!(p.evaluate("/private/x",None),Decision::Deny);
        assert_eq!(p.evaluate("/other",None),Decision::Pass);
    }
    #[test]fn boundaries_and_encoding(){
        let p=Policy::compile("Rewrite ^/a/(.*)$ /index.php?q=$1\nRedirect ^/b/(.*)$ /$1\nDeny ^/secret(?:/|$)").unwrap();
        assert_eq!(p.evaluate("/a/x&admin=1",None),Decision::Rewrite{path:"/index.php".into(),query:Some("q=x%26admin%3D1".into())});
        for raw in ["/b/secret","/b/.env","/b/SakerFile","/b/SakerFile.errors.log","/b/vendor/a","/a/%2f","/a/%252e","/a/../x"]{assert_eq!(p.evaluate(raw,None),Decision::Deny,"{raw}");}
        assert_eq!(p.evaluate("/b/a%20b",None),Decision::Redirect{location:"/a%20b".into(),status:302});
    }
    #[test]fn invalid_file_rejected_as_whole(){
        for text in ["Rewrite ^/x$ //evil.example [L]","Rewrite ^/x$ /../x","Rewrite ^/x$ /index.php?q=$1","Rewrite ^/x$ /x [QSA,QSD]","Deny [","Deny ^/x [R=301]","When Method POST {","Redirect ^/x$ https://evil.example","Deny ^/x\nBogus x","Rewrite ^/x$ /x [Z]"]{
            assert!(Policy::compile(text).is_err(),"{text}");
        }
        assert!(Policy::compile(&"Deny ^/x\n".repeat(65)).is_err());
        assert!(Policy::compile(&"x".repeat(MAX_FILE+1)).is_err());
        assert_eq!(Policy::compile("").unwrap().evaluate("/x",None),Decision::Pass);
    }
}
