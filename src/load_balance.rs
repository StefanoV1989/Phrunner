//! Per-route, per-generation smooth weighted round robin and passive circuit state.
use std::sync::{Arc,Mutex};
use std::time::Duration;
use tokio::time::Instant;
#[derive(Clone,Copy,serde::Deserialize)]
#[serde(rename_all="snake_case")]
pub enum Mode{RoundRobin,WeightedRoundRobin}
struct Member{weight:i64,score:i64,failures:u32,until:Option<Instant>,probe:bool,epoch:u64}
pub struct Group{members:Mutex<Vec<Member>>,threshold:u32,cooldown:Duration}
pub struct Selection{group:Arc<Group>,index:usize,epoch:u64,probe:bool,settled:bool}
impl Group{
    pub fn new(mode:Mode,weights:&[u32],threshold:u32,cooldown:Duration)->Result<Arc<Self>,&'static str>{
        if !(2..=8).contains(&weights.len())||weights.iter().any(|w|!(1..=100).contains(w))||
            matches!(mode,Mode::RoundRobin)&&weights.iter().any(|w|*w!=1)||
            !(1..=10).contains(&threshold)||!(100..=300000).contains(&(cooldown.as_millis())){return Err("invalid load balancing policy")}
        Ok(Arc::new(Self{members:Mutex::new(weights.iter().map(|&weight|Member{weight:weight as i64,score:0,failures:0,until:None,probe:false,epoch:0}).collect()),threshold,cooldown}))
    }
    pub fn select(self:&Arc<Self>)->Option<Selection>{
        let mut members=self.members.lock().ok()?;
        let now=Instant::now();let mut best=None;let mut total=0;
        for (i,m) in members.iter_mut().enumerate(){
            if m.probe||m.until.is_some_and(|t|t>now){m.score=0;continue}
            m.score=(m.score+m.weight).clamp(-10000,10000);
            total+=m.weight;
            if best.is_none_or(|(_,score)|m.score>score){best=Some((i,m.score))}
        }
        let (index,_)=best?;
        let m=&mut members[index];m.score-=total;
        let probe=m.until.is_some();
        if probe{m.probe=true;}
        Some(Selection{group:self.clone(),index,epoch:m.epoch,probe,settled:false})
    }
}
impl Selection{
    pub fn index(&self)->usize{self.index}
    pub fn is_probe(&self)->bool{self.probe}
    fn finish(&mut self,result:Option<bool>){
        if self.settled{return}
        self.settled=true;
        if let Ok(mut members)=self.group.members.lock(){
            let m=&mut members[self.index];
            if m.epoch!=self.epoch{return}
            if self.probe{m.probe=false;}
            match result{
                Some(true)=>{m.failures=0;m.until=None;},
                Some(false)=>{
                    m.failures=m.failures.saturating_add(1);
                    if self.probe||m.failures>=self.group.threshold{
                        m.until=Some(Instant::now()+self.group.cooldown);
                        m.epoch=m.epoch.wrapping_add(1);m.score=0;m.probe=false;
                    }
                },
                None=>{},
            }
        }
    }
    pub fn success(&mut self){self.finish(Some(true))}
    pub fn failure(&mut self){self.finish(Some(false))}
}
impl Drop for Selection{fn drop(&mut self){self.finish(None);}}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn weighted_distribution(){
        let g=Group::new(Mode::WeightedRoundRobin,&[3,1,2],2,Duration::from_secs(1)).unwrap();
        let mut counts=[0;3];
        for _ in 0..60{let mut s=g.select().unwrap();counts[s.index()]+=1;s.success();}
        assert_eq!(counts,[30,10,20]);
        assert!(Group::new(Mode::RoundRobin,&[2,1],2,Duration::from_secs(1)).is_err());
    }
    #[test]fn quarantine_and_stale_completion(){
        let g=Group::new(Mode::RoundRobin,&[1,1],1,Duration::from_millis(100)).unwrap();
        let mut first=g.select().unwrap();let mut second=g.select().unwrap();let mut stale=g.select().unwrap();
        assert_eq!(first.index(),stale.index());
        first.failure();stale.success();second.failure();
        assert!(g.select().is_none());
        // Advance quarantine deterministically without sleeping.
        {let mut m=g.members.lock().unwrap();for v in m.iter_mut(){v.until=Some(Instant::now());}}
        let p=g.select().unwrap();let mut q=g.select().unwrap();
        assert_ne!(p.index(),q.index());assert!(g.select().is_none());
        let i=p.index();drop(p);let mut p=g.select().unwrap();assert_eq!(p.index(),i);
        p.success();q.failure();
        assert_eq!(g.select().unwrap().index(),i);
    }
}
