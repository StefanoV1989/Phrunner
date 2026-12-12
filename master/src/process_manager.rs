//! Native process supervision policy, independent of HTTP and PHP.
//! Time inputs are monotonic milliseconds, never wall-clock timestamps.
//! The executor must reap the complete owned cgroup before calling exited().
use serde::{Deserialize,Serialize};
use std::{collections::{HashMap,HashSet},path::{Path,PathBuf}};

fn default_retries()->u32{10}
fn default_delay()->u64{1000}
fn default_max_delay()->u64{60000}
fn default_stable()->u64{30000}
fn default_stop()->u64{15000}
fn default_downtime_alert()->u64{30000}

#[derive(Clone,Copy,Default,Deserialize,Serialize,PartialEq,Eq,Debug)]
#[serde(rename_all="snake_case")]
pub enum Restart { Never, #[default] OnFailure, Always }

#[derive(Clone,Deserialize,Serialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    #[serde(default)] pub restart:Restart,
    #[serde(default="default_retries")] pub max_retries:u32,
    #[serde(default="default_delay")] pub initial_delay_ms:u64,
    #[serde(default="default_max_delay")] pub max_delay_ms:u64,
    #[serde(default="default_stable")] pub stable_ms:u64,
    #[serde(default="default_stop")] pub stop_timeout_ms:u64,
    #[serde(default="default_downtime_alert")] pub downtime_alert_ms:u64,
}
impl Default for Policy {
    fn default()->Self{Self{restart:Restart::OnFailure,max_retries:default_retries(),initial_delay_ms:default_delay(),max_delay_ms:default_max_delay(),stable_ms:default_stable(),stop_timeout_ms:default_stop(),downtime_alert_ms:default_downtime_alert()}}
}
impl Policy {
    pub fn validate(&self)->Result<(), &'static str>{
        if self.max_retries>1000 || !(100..=60000).contains(&self.initial_delay_ms)
            || self.max_delay_ms<self.initial_delay_ms || self.max_delay_ms>3600000
            || !(1000..=86400000).contains(&self.stable_ms)
            || !(100..=300000).contains(&self.stop_timeout_ms)
            || self.downtime_alert_ms>86400000 {
            return Err("invalid process restart policy");
        }
        Ok(())
    }
    fn delay(&self,failures:u32)->u64{
        self.initial_delay_ms.saturating_mul(1u64.checked_shl(failures.saturating_sub(1)).unwrap_or(u64::MAX)).min(self.max_delay_ms)
    }
}

// Administrator-owned definition. Never deserialize this from an untrusted
// tenant request. Site identity, selected PHP runtime, cgroup and cwd
// authorization are resolved by the executor, not by these syntax checks.
#[derive(Clone,Deserialize,Serialize)]
#[serde(deny_unknown_fields)]
pub struct Definition {
    pub name:String,
    pub executable:PathBuf,
    #[serde(default)] pub args:Vec<String>,
    pub cwd:PathBuf,
    #[serde(default)] pub env:HashMap<String,String>,
    #[serde(default)] pub policy:Policy,
    #[serde(default,skip_serializing_if="Option::is_none")] pub health:Option<crate::process_health::Config>,
    #[serde(default)] pub logs:crate::process_logs::Policy,
}
pub fn safe_name(s:&str)->bool{
    !s.is_empty() && s.len()<=64 && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'_'|b'-'))
}
fn safe_path(p:&Path)->bool{
    p.is_absolute() && p.to_str().is_some_and(|s|s.len()<=4096&&!s.contains('\0'))
        && !p.components().any(|c|matches!(c,std::path::Component::ParentDir))
}
impl Definition {
    pub fn validate(&self)->Result<(), &'static str>{
        self.policy.validate()?;self.logs.validate()?;
        if let Some(health)=&self.health{health.validate()?;if health.restart_on_unhealthy&&self.policy.restart==Restart::Never{return Err("health restart requires restart policy")}}
        if !safe_name(&self.name)||(self.executable!=Path::new("php")&&!safe_path(&self.executable))||!safe_path(&self.cwd)
            ||self.args.len()>128||self.env.len()>128{return Err("invalid process definition")}
        let mut total=0usize;
        for arg in &self.args{
            if arg.len()>8192||arg.contains('\0'){return Err("invalid process argument")}
            total=total.saturating_add(arg.len()+1);
        }
        for (k,v) in &self.env{
            if k.is_empty()||k.len()>128||!k.as_bytes()[0].is_ascii_alphabetic()&&k.as_bytes()[0]!=b'_'
                ||!k.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'_')
                ||v.len()>8192||v.contains('\0'){return Err("invalid process environment")}
            total=total.saturating_add(k.len()+v.len()+2);
        }
        if total>65536{return Err("process arguments and environment exceed limit")}
        Ok(())
    }
}
pub fn validate_definitions(items:&[Definition])->Result<(), &'static str>{
    if items.len()>128{return Err("too many process definitions")}
    let mut names=HashSet::new();
    for item in items {item.validate()?;if !names.insert(&item.name){return Err("duplicate process name")}}
    Ok(())
}

#[derive(Clone,Copy,Debug,Deserialize,Serialize,PartialEq,Eq)]
#[serde(rename_all="snake_case")]
pub enum Phase{Stopped,Starting,Running,Stopping,Backoff,Failed,Completed}

#[derive(Clone,Copy,Debug,Deserialize,Serialize,PartialEq,Eq)]
#[serde(rename_all="snake_case",tag="kind",content="value")]
pub enum Outcome{Exit(i32),Signal(i32),SpawnFailed}
impl Outcome{pub fn success(self)->bool{matches!(self,Self::Exit(0))}}

#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum Action{None,Spawn,Terminate,Kill}

#[derive(Debug,Serialize)]
pub struct State{
    pub phase:Phase,
    pub desired_running:bool,
    pub launches:u64,
    pub consecutive_failures:u32,
    pub last_outcome:Option<Outcome>,
    pub last_uptime_ms:Option<u64>,
    pub down_since_ms:Option<u64>,
    pub last_downtime_ms:Option<u64>,
    pub started_ms:Option<u64>,
    pub retry_at_ms:Option<u64>,
    #[serde(skip)] stop_at_ms:Option<u64>,
    #[serde(skip)] restart_after_stop:bool,
    #[serde(skip)] health_abort:bool,
}
impl Default for State{
    fn default()->Self{Self{phase:Phase::Stopped,desired_running:false,launches:0,consecutive_failures:0,last_outcome:None,last_uptime_ms:None,down_since_ms:None,last_downtime_ms:None,started_ms:None,retry_at_ms:None,stop_at_ms:None,restart_after_stop:false,health_abort:false}}
}
impl State{
    pub fn start(&mut self,now:u64)->Action{
        if matches!(self.phase,Phase::Starting|Phase::Running|Phase::Stopping){return Action::None}
        self.desired_running=true;
        self.consecutive_failures=0;
        self.down_since_ms.get_or_insert(now);
        self.begin()
    }
    pub fn restore(&mut self,now:u64,running:bool,terminal:Option<Phase>,failures:u32,outcome:Option<Outcome>,p:&Policy)->Action{
        self.last_outcome=outcome;self.consecutive_failures=failures;
        if !running{self.phase=terminal.unwrap_or(Phase::Stopped);return Action::None}
        if failures>p.max_retries{self.phase=Phase::Failed;return Action::None}
        self.desired_running=true;self.down_since_ms=Some(now);self.begin()
    }
    fn begin(&mut self)->Action{
        self.phase=Phase::Starting;self.retry_at_ms=None;
        self.launches=self.launches.saturating_add(1);Action::Spawn
    }
    pub fn spawned(&mut self,now:u64)->Result<(), &'static str>{
        if self.phase!=Phase::Starting{return Err("unexpected process spawn")}
        self.phase=Phase::Running;self.started_ms=Some(now);
        self.last_downtime_ms=self.down_since_ms.take().map(|t|now.saturating_sub(t));
        Ok(())
    }
    pub fn stop(&mut self,now:u64,p:&Policy)->Action{
        self.desired_running=false;self.restart_after_stop=false;self.health_abort=false;self.retry_at_ms=None;self.down_since_ms=None;
        match self.phase{
            Phase::Running|Phase::Starting=>{self.phase=Phase::Stopping;self.stop_at_ms=Some(now.saturating_add(p.stop_timeout_ms));Action::Terminate}
            Phase::Stopping=>Action::None,
            _=>{self.phase=Phase::Stopped;Action::None}
        }
    }
    pub fn restart(&mut self,now:u64,p:&Policy)->Action{
        if matches!(self.phase,Phase::Running|Phase::Starting|Phase::Stopping){
            let a=self.stop(now,p);self.desired_running=true;self.restart_after_stop=true;a
        }else{self.start(now)}
    }
    pub fn unhealthy(&mut self,now:u64,p:&Policy)->Action{
        if self.phase!=Phase::Running||!self.desired_running||p.restart==Restart::Never{return Action::None}
        self.health_abort=true;self.restart_after_stop=false;self.phase=Phase::Stopping;
        self.stop_at_ms=Some(now.saturating_add(p.stop_timeout_ms));Action::Terminate
    }
    pub fn unexpected_exit(&self,outcome:Outcome,p:&Policy)->bool{
        self.health_abort||self.phase!=Phase::Stopping&&self.desired_running&&(!outcome.success()||p.restart==Restart::Always)
    }
    pub fn exited(&mut self,now:u64,outcome:Outcome,p:&Policy)->Result<Action,&'static str>{
        if !matches!(self.phase,Phase::Starting|Phase::Running|Phase::Stopping){return Err("unexpected process exit")}
        let health_abort=std::mem::take(&mut self.health_abort);
        let stopping=self.phase==Phase::Stopping&&!health_abort;
        self.last_uptime_ms=self.started_ms.take().map(|t|now.saturating_sub(t));
        self.last_outcome=Some(outcome);
        self.down_since_ms.get_or_insert(now);
        self.stop_at_ms=None;
        if stopping{
            self.phase=Phase::Stopped;
            if std::mem::take(&mut self.restart_after_stop)&&self.desired_running{
                self.consecutive_failures=0;return Ok(self.begin())
            }
            self.down_since_ms=None;return Ok(Action::None)
        }
        if !health_abort&&self.last_uptime_ms.is_some_and(|t|t>=p.stable_ms){self.consecutive_failures=0}
        let retry=self.desired_running && match p.restart{Restart::Never=>false,Restart::OnFailure=>health_abort||!outcome.success(),Restart::Always=>true};
        if !retry{
            self.desired_running=false;
            self.phase=if outcome.success(){Phase::Completed}else{Phase::Failed};
            return Ok(Action::None)
        }
        // A stable run starts a new retry budget. Even clean rapid exits in
        // Always mode consume it, preventing an endless tight restart loop.
        self.consecutive_failures=self.consecutive_failures.saturating_add(1);
        if self.consecutive_failures>p.max_retries{
            self.phase=Phase::Failed;self.desired_running=false;return Ok(Action::None)
        }
        self.phase=Phase::Backoff;
        self.retry_at_ms=Some(now.saturating_add(p.delay(self.consecutive_failures)));
        Ok(Action::None)
    }
    pub fn tick(&mut self,now:u64)->Action{
        if self.phase==Phase::Backoff&&self.desired_running&&self.retry_at_ms.is_some_and(|t|now>=t){return self.begin()}
        if self.phase==Phase::Stopping&&self.stop_at_ms.is_some_and(|t|now>=t){self.stop_at_ms=None;return Action::Kill}
        Action::None
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn health_restart_uses_retry_budget_even_after_clean_exit(){
        let p=Policy{max_retries:1,..Policy::default()};let mut s=State::default();
        s.start(0);s.spawned(0).unwrap();assert_eq!(s.unhealthy(40000,&p),Action::Terminate);
        s.exited(40001,Outcome::Exit(0),&p).unwrap();assert_eq!(s.phase,Phase::Backoff);
        assert_eq!(s.tick(41001),Action::Spawn);s.spawned(41001).unwrap();
        assert_eq!(s.unhealthy(81001,&p),Action::Terminate);
        s.exited(81002,Outcome::Exit(0),&p).unwrap();assert_eq!(s.phase,Phase::Failed);
    }
    #[test]fn crash_backoff_and_downtime(){
        let p=Policy::default();let mut s=State::default();
        assert_eq!(s.start(0),Action::Spawn);s.spawned(5).unwrap();
        assert_eq!(s.exited(100,Outcome::Exit(2),&p),Ok(Action::None));
        assert_eq!(s.phase,Phase::Backoff);assert_eq!(s.retry_at_ms,Some(1100));
        assert_eq!(s.tick(1099),Action::None);assert_eq!(s.tick(1100),Action::Spawn);
        s.spawned(1105).unwrap();assert_eq!(s.last_downtime_ms,Some(1005));
        assert_eq!(s.last_uptime_ms,Some(95));assert_eq!(s.launches,2);
    }
    #[test]fn crash_loop_breaker_and_stable_reset(){
        let p=Policy{max_retries:1,..Policy::default()};let mut s=State::default();
        s.start(0);s.spawned(0).unwrap();s.exited(5,Outcome::Signal(9),&p).unwrap();
        s.tick(1005);s.spawned(1005).unwrap();s.exited(40000,Outcome::Signal(9),&p).unwrap();
        assert_eq!(s.consecutive_failures,1);s.tick(41000);s.spawned(41000).unwrap();
        s.exited(41001,Outcome::Exit(1),&p).unwrap();assert_eq!(s.phase,Phase::Failed);
        assert_eq!(s.tick(u64::MAX),Action::None);
    }
    #[test]fn unexpected_exit_excludes_operator_stop_and_completed_one_shot(){
        let p=Policy::default();let mut s=State::default();s.start(0);s.spawned(1).unwrap();
        assert!(!s.unexpected_exit(Outcome::Exit(0),&p));
        assert!(s.unexpected_exit(Outcome::Exit(2),&p));
        let always=Policy{restart:Restart::Always,..Policy::default()};
        assert!(s.unexpected_exit(Outcome::Exit(0),&always));
        s.stop(2,&p);assert!(!s.unexpected_exit(Outcome::Signal(15),&p));
    }
    #[test]fn intentional_stop_and_restart(){
        let p=Policy::default();let mut s=State::default();
        s.start(0);s.spawned(1).unwrap();assert_eq!(s.restart(10,&p),Action::Terminate);
        assert_eq!(s.tick(15009),Action::None);assert_eq!(s.tick(15010),Action::Kill);
        assert_eq!(s.exited(15011,Outcome::Signal(9),&p),Ok(Action::Spawn));s.spawned(15012).unwrap();
        assert_eq!(s.stop(15013,&p),Action::Terminate);assert_eq!(s.exited(15014,Outcome::Signal(15),&p),Ok(Action::None));
        assert_eq!(s.phase,Phase::Stopped);assert_eq!(s.tick(u64::MAX),Action::None);
    }
    #[test]fn clean_exit_and_always_loop(){
        let mut s=State::default();let mut p=Policy::default();
        s.start(0);s.spawned(0).unwrap();s.exited(1,Outcome::Exit(0),&p).unwrap();assert_eq!(s.phase,Phase::Completed);
        p.restart=Restart::Always;p.max_retries=0;
        s.start(2);s.spawned(2).unwrap();s.exited(3,Outcome::Exit(0),&p).unwrap();assert_eq!(s.phase,Phase::Failed);
    }
    #[test]fn failed_spawn_and_cancel_backoff(){
        let p=Policy::default();let mut s=State::default();s.start(0);
        s.exited(10,Outcome::SpawnFailed,&p).unwrap();assert_eq!(s.phase,Phase::Backoff);
        assert_eq!(s.stop(11,&p),Action::None);assert_eq!(s.tick(u64::MAX),Action::None);
        assert!(s.spawned(12).is_err());
    }
    #[test]fn config_rejects_unsafe_syntax(){
        let good=r#"name="ariel-sync"
executable="/usr/bin/php"
cwd="/srv/ariel"
args=["ariel","sync:run"]"#;
        let d:Definition=toml::from_str(good).unwrap();assert!(d.validate().is_ok());
        let duplicate:Definition=toml::from_str(good).unwrap();assert!(validate_definitions(&[d,duplicate]).is_err());
        let bad:Definition=toml::from_str(&good.replace("ariel-sync","../escape")).unwrap();assert!(bad.validate().is_err());
        let managed:Definition=toml::from_str(&good.replace("/usr/bin/php","php")).unwrap();assert!(managed.validate().is_ok());
        let bad:Definition=toml::from_str(&good.replace("/usr/bin/php","unknown")).unwrap();assert!(bad.validate().is_err());
        let bad:Definition=toml::from_str(&good.replace("/srv/ariel","/srv/../etc")).unwrap();assert!(bad.validate().is_err());
        assert!(toml::from_str::<Definition>(&format!("{good}\nunknown=true")).is_err());
    }
}
