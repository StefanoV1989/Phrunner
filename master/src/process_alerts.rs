//! Alert-oriented signals derived from process supervision, not delivery.
//! No network, provider credentials or untrusted application output.
use serde_json::Value;
#[derive(Default)]
pub struct Incident{
    since:Option<u64>,
    threshold_sent:bool,
}
impl Incident{
    pub fn begin(&mut self,now:u64){self.since.get_or_insert(now);}
    pub fn active(&self)->bool{self.since.is_some()}
    pub fn duration(&self,now:u64)->Option<u64>{self.since.map(|t|now.saturating_sub(t))}
    pub fn clear(&mut self){*self=Self::default();}
    pub fn threshold(&mut self,now:u64,limit:u64)->bool{
        if limit==0||self.threshold_sent||!self.duration(now).is_some_and(|d|d>=limit){return false}
        self.threshold_sent=true;true
    }
}
#[derive(Default)]
pub struct Resources{
    memory_max:u64,oom:u64,oom_kill:u64,pids_max:u64,
}
impl Resources{
    pub fn observe(&mut self,metrics:&Value)->(bool,bool){
        let read=|group:&str,key:&str|metrics[group][key].as_u64();
        let (Some(memory_max),Some(oom),Some(oom_kill),Some(pids_max))=(read("memory_events","max"),read("memory_events","oom"),read("memory_events","oom_kill"),read("pids_events","max"))else{return (false,false)};
        let memory=memory_max>self.memory_max||oom>self.oom||oom_kill>self.oom_kill;
        let pids=pids_max>self.pids_max;
        *self=Self{memory_max,oom,oom_kill,pids_max};(memory,pids)
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn threshold_once_until_recovery(){
        let mut i=Incident::default();i.begin(100);i.begin(200);
        assert_eq!(i.duration(200),Some(100));assert!(!i.threshold(399,300));assert!(i.threshold(400,300));
        assert!(!i.threshold(500,300));i.clear();assert!(!i.active());
        i.begin(600);assert!(!i.threshold(1000,0));assert!(i.threshold(1000,300));
    }
    #[test]fn resource_changes_not_repeated_samples(){
        let mut r=Resources::default();
        let m=serde_json::json!({"memory_events":{"max":2,"oom":0,"oom_kill":0},"pids_events":{"max":1}});
        assert_eq!(r.observe(&m),(true,true));assert_eq!(r.observe(&m),(false,false));
        assert_eq!(r.observe(&Value::Null),(false,false));assert_eq!(r.observe(&m),(false,false));
    }
}
