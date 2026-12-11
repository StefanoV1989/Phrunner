//! Master-side routing state for QUIC v1. Only invariant header fields are
//! inspected here; no application payload or tenant TLS private key.
//! A caller must authenticate generation IPC, classify initial TLS ClientHello
//! and enforce egress anti-amplification before wiring this to a public socket.
use std::{collections::{HashMap,HashSet},net::SocketAddr,time::{Duration,Instant}};
pub const CID_LEN:usize=20;
const MAX_GENERATIONS:usize=128;
const MAX_CIDS:usize=131072;
const MAX_PER_GENERATION:usize=16384;
const MAX_INITIALS:usize=4096;
const INITIAL_TTL:Duration=Duration::from_secs(10);
type Cid=[u8;CID_LEN];
pub type Generation=u64;
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum Decision{
    Generation(Generation),
    ClassifyInitial,
    Drop,
}
#[derive(Debug,PartialEq,Eq)]
struct Header<'a>{cid:&'a[u8],initial:bool}
fn header(packet:&[u8])->Option<Header<'_>>{
    let first=*packet.first()?;
    if first&0x80==0{
        // Short-header CID size is fixed by our future endpoint generator.
        return Some(Header{cid:packet.get(1..1+CID_LEN)?,initial:false})
    }
    if packet.get(1..5)?!=[0,0,0,1]{return None} // only QUIC v1 in this profile
    let dcid_len=*packet.get(5)? as usize;
    if dcid_len>20{return None}
    let cid=packet.get(6..6+dcid_len)?;
    let scid_len=*packet.get(6+dcid_len)? as usize;
    if scid_len>20{return None}
    let _=packet.get(7+dcid_len..7+dcid_len+scid_len)?;
    if first&0x40==0{return None}
    Some(Header{cid,initial:first&0x30==0&&packet.len()>=1200&&dcid_len>=8})
}
#[derive(Clone,Hash,PartialEq,Eq)]
struct Initial{peer:SocketAddr,cid:Vec<u8>}
struct Owner{site:u32,active:bool,cids:HashSet<Cid>}
#[derive(Default)]
pub struct Routes{
    owners:HashMap<Generation,Owner>,
    sites:HashMap<u32,Generation>,
    cids:HashMap<Cid,Generation>,
    initials:HashMap<Initial,(Generation,Instant)>,
}
impl Routes{
    // Generation ID is assigned by trusted master, never supplied by UDP peer.
    pub fn prepare(&mut self,site:u32,generation:Generation)->bool{
        if generation==0||self.owners.len()>=MAX_GENERATIONS||self.owners.contains_key(&generation){return false}
        self.owners.insert(generation,Owner{site,active:false,cids:HashSet::new()});true
    }
    pub fn publish(&mut self,generation:Generation)->bool{
        let Some(owner)=self.owners.get_mut(&generation)else{return false};
        let site=owner.site;owner.active=true;
        if let Some(old)=self.sites.insert(site,generation){
            if old!=generation{if let Some(o)=self.owners.get_mut(&old){o.active=false;}}
        }
        true
    }
    // Only the authenticated channel of the issuing generation may register
    // freshly generated exact CIDs. No visible site/generation prefix.
    pub fn register(&mut self,generation:Generation,cid:Cid)->bool{
        let Some(owner)=self.owners.get_mut(&generation)else{return false};
        if let Some(previous)=self.cids.get(&cid){return *previous==generation}
        if self.cids.len()>=MAX_CIDS||owner.cids.len()>=MAX_PER_GENERATION{return false}
        self.cids.insert(cid,generation);owner.cids.insert(cid);true
    }
    pub fn unregister(&mut self,generation:Generation,cid:&Cid)->bool{
        if self.cids.get(cid)!=Some(&generation){return false}
        self.cids.remove(cid);
        if let Some(o)=self.owners.get_mut(&generation){o.cids.remove(cid);}
        true
    }
    // After independent ClientHello classification, bind only the exact
    // original client address + CID to the currently published site.
    pub fn bind_initial(&mut self,site:u32,peer:SocketAddr,packet:&[u8],now:Instant)->Option<Generation>{
        let h=header(packet)?;
        if !h.initial{return None}
        let key=Initial{peer,cid:h.cid.to_vec()};
        if let Some((generation,until))=self.initials.get(&key){
            if *until>now{return self.owners.get(generation).filter(|o|o.site==site).map(|_|*generation)}
        }
        self.initials.remove(&key);
        let generation=*self.sites.get(&site)?;
        if self.initials.len()>=MAX_INITIALS{return None}
        self.initials.insert(key,(generation,now+INITIAL_TTL));Some(generation)
    }
    pub fn route(&self,peer:SocketAddr,packet:&[u8],now:Instant)->Decision{
        let Some(h)=header(packet)else{return Decision::Drop};
        if let Ok(cid)=<&Cid>::try_from(h.cid){
            if let Some(generation)=self.cids.get(cid){return Decision::Generation(*generation)}
        }
        if !h.initial{return Decision::Drop}
        let key=Initial{peer,cid:h.cid.to_vec()};
        if let Some((generation,until))=self.initials.get(&key){
            if *until>now{return Decision::Generation(*generation)}
        }
        Decision::ClassifyInitial
    }
    pub fn reap_initials(&mut self,now:Instant){self.initials.retain(|_,(_,until)|*until>now);}
    pub fn remove(&mut self,generation:Generation){
        if let Some(owner)=self.owners.remove(&generation){
            if self.sites.get(&owner.site)==Some(&generation){self.sites.remove(&owner.site);}
            for cid in owner.cids{self.cids.remove(&cid);}
            self.initials.retain(|_,(g,_)|*g!=generation);
        }
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    fn short(cid:&Cid)->Vec<u8>{let mut p=vec![0x40];p.extend_from_slice(cid);p.extend_from_slice(&[0;32]);p}
    fn initial(cid:&[u8])->Vec<u8>{let mut p=vec![0xc0,0,0,0,1,cid.len() as u8];p.extend_from_slice(cid);p.push(0);p.resize(1200,0);p}
    fn peer()->SocketAddr{"192.0.2.1:12345".parse().unwrap()}
    #[test]fn generation_affinity_and_site_isolation(){
        let mut r=Routes::default();let now=Instant::now();
        assert!(r.prepare(1,11));assert!(r.publish(11));
        assert!(r.prepare(2,21));assert!(r.publish(21));
        let old=[1;CID_LEN];let other=[2;CID_LEN];let new=[3;CID_LEN];
        assert!(r.register(11,old));assert!(r.register(21,other));
        assert!(!r.register(21,old));assert!(!r.unregister(21,&old));
        assert_eq!(r.route(peer(),&short(&old),now),Decision::Generation(11));
        assert_eq!(r.route(peer(),&short(&other),now),Decision::Generation(21));
        let packet=initial(&[9;8]);
        assert_eq!(r.route(peer(),&packet,now),Decision::ClassifyInitial);
        assert_eq!(r.bind_initial(1,peer(),&packet,now),Some(11));
        assert_eq!(r.bind_initial(2,peer(),&packet,now),None);
        assert!(r.prepare(1,12));assert!(r.register(12,new));assert!(r.publish(12));
        assert_eq!(r.route(peer(),&packet,now),Decision::Generation(11));
        assert_eq!(r.bind_initial(1,peer(),&initial(&[8;8]),now),Some(12));
        assert_eq!(r.route(peer(),&short(&old),now),Decision::Generation(11));
        r.remove(11);
        assert_eq!(r.route(peer(),&short(&old),now),Decision::Drop);
        assert_eq!(r.route(peer(),&short(&new),now),Decision::Generation(12));
        assert_eq!(r.route(peer(),&short(&other),now),Decision::Generation(21));
    }
    #[test]fn unknown_and_expiring_initials(){
        let mut r=Routes::default();let now=Instant::now();let p=initial(&[1;8]);
        assert!(r.prepare(1,1));assert!(r.publish(1));
        assert_eq!(r.bind_initial(1,peer(),&p,now),Some(1));
        assert_eq!(r.route("192.0.2.1:12346".parse().unwrap(),&p,now),Decision::ClassifyInitial);
        assert_eq!(r.route(peer(),&short(&[0;CID_LEN]),now),Decision::Drop);
        assert_eq!(r.route(peer(),&p[..100],now),Decision::Drop);
        let mut unsupported=p.clone();unsupported[4]=2;
        assert_eq!(r.route(peer(),&unsupported,now),Decision::Drop);
        for i in 0..7{assert_eq!(r.route(peer(),&p[..i],now),Decision::Drop);}
        r.reap_initials(now+INITIAL_TTL);
        assert_eq!(r.route(peer(),&p,now+INITIAL_TTL),Decision::ClassifyInitial);
        assert_eq!(r.bind_initial(2,peer(),&p,now),None);
    }
}
