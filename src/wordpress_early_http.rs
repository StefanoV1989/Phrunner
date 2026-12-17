//! Narrow request classification for the WordPress early frontend fixture.
//! Only HTTP metadata is inspected. This does not verify site readiness,
//! read files, or authorize unrelated PHP entrypoints.
pub fn eligible(method:&str,path:&str,query:Option<&str>,needs_classic:bool)->bool{
    if needs_classic||method!="GET"||path!="/" {return false}
    let Some(query)=query else{return true};
    if query.is_empty(){return true}
    if query.len()>1024 {return false}
    let mut seen=0u8;
    for part in query.split('&'){
        let Some((key,value))=part.split_once('=') else{return false};
        let bit=match key{
            "s" if safe_search(value.as_bytes())=>1,
            "p" if positive_decimal(value)=>2,
            "paged" if positive_decimal(value)=>4,
            _=>return false,
        };
        if seen&bit!=0{return false}
        seen|=bit;
    }
    true
}

fn positive_decimal(value:&str)->bool{
    !value.is_empty()&&value.len()<=10&&value.bytes().all(|b|b.is_ascii_digit())
}
fn hex(b:u8)->Option<u8>{
    match b{b'0'..=b'9'=>Some(b-b'0'),b'A'..=b'F'=>Some(b-b'A'+10),b'a'..=b'f'=>Some(b-b'a'+10),_=>None}
}
fn safe_search(mut bytes:&[u8])->bool{
    while let Some((&b,rest))=bytes.split_first(){
        bytes=rest;
        if b==b'%'{
            let [a,b,tail @ ..]=bytes else{return false};
            let (Some(a),Some(b))=(hex(*a),hex(*b)) else{return false};
            let decoded=a*16+b;
            if decoded<32||decoded==127{return false}
            bytes=tail;
        }else if !b.is_ascii_alphanumeric()&&!b"-._~+ *".contains(&b){
            return false
        }
    }
    true
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn supported_and_classic_only_shapes_are_distinct(){
        for q in [None,Some(""),Some("p=4"),Some("p=999999"),Some("s=hello+world"),Some("s=%E6%9D%B1%E4%BA%AC&paged=2")]{
            assert!(eligible("GET","/",q,false),"{q:?}");
        }
        for q in ["rest_route=%2Fwp%2Fv2", "preview=true","s[]=x","s=a&s=b","s=x;p=2","s=%00","s=%0d","s=%zz","p=2%30","p=","p=1&","x","s=one=two"]{
            assert!(!eligible("GET","/",Some(q),false),"{q:?}");
        }
        for path in ["/wp-admin/","/wp-admin/admin-ajax.php","/wp-admin/admin-post.php","/wp-login.php","/wp-json/","/feed/"]{
            assert!(!eligible("GET",path,None,false),"{path}");
        }
        assert!(!eligible("GET","/",None,true));
        assert!(!eligible("POST","/",None,false));
        assert!(!eligible("HEAD","/",None,false));
    }
}
