//! First failover checkpoint: administrator-provisioned standby, no CA order
//! and no request path hooks. Native standby lifecycle follows separately.
use serde::Deserialize;
use std::path::PathBuf;
fn prepare_default()->u16{14}
fn margin_default()->u16{75}
fn yes()->bool{true}
#[derive(Clone,Debug,Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Policy{
    pub email:String,
    pub primary_certificate:PathBuf,
    pub primary_private_key:PathBuf,
    pub standby_certificate:Option<PathBuf>,
    pub standby_private_key:Option<PathBuf>,
    pub trust_ca:Option<PathBuf>,
    #[serde(default="prepare_default")]pub prepare_days:u16,
    #[serde(default="margin_default")]pub activation_margin_minutes:u16,
    #[serde(default="yes")]pub auto_restore:bool,
}
impl Policy{
    pub fn validate(&self)->Result<(),Box<dyn std::error::Error>>{
        if !(1..=30).contains(&self.prepare_days)||!(5..=1440).contains(&self.activation_margin_minutes)||
            self.margin_seconds()>self.prepare_seconds(){return Err("invalid failover preparation or activation margin".into())}
        if self.standby_certificate.is_some()!=self.standby_private_key.is_some(){return Err("standby certificate and key must be specified together".into())}
        if self.standby_certificate.as_ref()==Some(&self.primary_certificate)||self.standby_private_key.as_ref()==Some(&self.primary_private_key)||
            self.primary_certificate==self.primary_private_key||self.standby_certificate.is_some()&&self.standby_certificate==self.standby_private_key{
            return Err("failover requires separate primary and standby material".into())
        }
        Ok(())
    }
    pub fn margin_seconds(&self)->i64{i64::from(self.activation_margin_minutes)*60}
    pub fn prepare_seconds(&self)->i64{i64::from(self.prepare_days)*86400}
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub(crate) enum Choice{KeepPrimary,KeepStandby,ActivateStandby,RefreshStandby,RestorePrimary,Unavailable}
impl Choice{
    pub fn name(self)->&'static str{match self{Self::KeepPrimary=>"keep-primary",Self::KeepStandby=>"keep-standby",Self::ActivateStandby=>"activate-standby",Self::RefreshStandby=>"refresh-standby",Self::RestorePrimary=>"restore-primary",Self::Unavailable=>"unavailable"}}
}
pub(crate) fn choose(active_primary:bool,primary_usable:bool,standby_usable:bool,auto_restore:bool)->Choice{
    if active_primary{
        if primary_usable{Choice::KeepPrimary}else if standby_usable{Choice::ActivateStandby}else{Choice::Unavailable}
    }else if primary_usable&&(auto_restore||!standby_usable){
        Choice::RestorePrimary
    }else if standby_usable{Choice::KeepStandby}else{Choice::Unavailable}
}
// Selection of a newer committed native standby is distinct from the first
// fallback. A healthy primary always keeps priority if restore is enabled.
pub(crate) fn refresh_choice(choice:Choice,active_previous:bool)->Choice{
    if active_previous&&choice==Choice::KeepStandby{Choice::RefreshStandby}else{choice}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn refresh_only_when_previous_standby_active(){
        assert_eq!(refresh_choice(Choice::KeepStandby,true),Choice::RefreshStandby);
        assert_eq!(refresh_choice(Choice::KeepStandby,false),Choice::KeepStandby);
        assert_eq!(refresh_choice(Choice::RestorePrimary,true),Choice::RestorePrimary);
        assert_eq!(refresh_choice(Choice::Unavailable,true),Choice::Unavailable);
    }
    #[test]fn selection_preserves_priority(){
        assert_eq!(choose(true,true,true,true),Choice::KeepPrimary);
        assert_eq!(choose(true,false,true,true),Choice::ActivateStandby);
        assert_eq!(choose(true,false,false,true),Choice::Unavailable);
        assert_eq!(choose(false,true,true,true),Choice::RestorePrimary);
        assert_eq!(choose(false,true,true,false),Choice::KeepStandby);
        assert_eq!(choose(false,true,false,false),Choice::RestorePrimary);
        assert_eq!(choose(false,false,true,true),Choice::KeepStandby);
        assert_eq!(choose(false,false,false,true),Choice::Unavailable);
    }
    #[test]fn policy_defaults_and_bounds(){
        let text=r#"email="admin@example.com"
primary_certificate="/root/primary.pem"
primary_private_key="/root/primary.key"
"#;
        let p:Policy=toml::from_str(text).unwrap();p.validate().unwrap();
        assert_eq!(p.prepare_days,14);assert_eq!(p.activation_margin_minutes,75);assert!(p.auto_restore);
        let p:Policy=toml::from_str(&format!("{text}prepare_days=0\n")).unwrap();assert!(p.validate().is_err());
        let p:Policy=toml::from_str(&format!("{text}standby_certificate=\"/root/standby.pem\"\n")).unwrap();assert!(p.validate().is_err());
    }
}
