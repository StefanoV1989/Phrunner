//! Five-field cron schedule evaluator. UTC minute identities avoid duplicate
//! dispatch on ordinary restart and wall-clock rollback. IANA zones provide
//! local calendar matching; repeated DST minutes are distinct UTC slots.
use chrono::{Datelike,TimeZone,Timelike,Utc};
use chrono_tz::Tz;
use serde::{Deserialize,Serialize};
const MAX_SCAN:i64=1440;
fn invalid()->&'static str{"invalid five-field cron expression"}
#[derive(Clone,Debug)]
struct Field{bits:u64,wildcard:bool}
impl Field{
    fn parse(raw:&str,min:u32,max:u32,weekday:bool)->Result<Self,&'static str>{
        if raw.is_empty()||raw.len()>128{return Err(invalid())}
        let mut bits=0u64;
        for item in raw.split(','){
            let (range,step)=if let Some((a,b))=item.split_once('/'){
                let step=b.parse::<u32>().map_err(|_|invalid())?;
                if step==0||step>max-min+1{return Err(invalid())}
                (a,step)
            }else{(item,1)};
            let (lo,hi)=if range=="*"{(min,max)}else if let Some((a,b))=range.split_once('-'){
                (a.parse::<u32>().map_err(|_|invalid())?,b.parse::<u32>().map_err(|_|invalid())?)
            }else{
                if item.contains('/'){return Err(invalid())}
                let value=range.parse::<u32>().map_err(|_|invalid())?;(value,value)
            };
            if lo<min||hi>max||lo>hi{return Err(invalid())}
            for n in (lo..=hi).step_by(step as usize){bits|=1u64<<if weekday&&n==7{0}else{n};}
        }
        Ok(Self{bits,wildcard:raw.starts_with('*')})
    }
    fn has(&self,n:u32)->bool{self.bits&(1u64<<n)!=0}
}
#[derive(Clone,Debug)]
pub struct Schedule{minute:Field,hour:Field,day:Field,month:Field,weekday:Field,zone:Tz}
impl Schedule{
    pub fn parse(expression:&str,timezone:&str)->Result<Self,&'static str>{
        if expression.len()>256||timezone.len()>128{return Err(invalid())}
        let parts:Vec<_>=expression.split_whitespace().collect();
        if parts.len()!=5{return Err(invalid())}
        Ok(Self{
            minute:Field::parse(parts[0],0,59,false)?,
            hour:Field::parse(parts[1],0,23,false)?,
            day:Field::parse(parts[2],1,31,false)?,
            month:Field::parse(parts[3],1,12,false)?,
            weekday:Field::parse(parts[4],0,7,true)?,
            zone:timezone.parse().map_err(|_|"invalid IANA timezone")?,
        })
    }
    pub fn matches(&self,utc_minute:i64)->bool{
        let Some(seconds)=utc_minute.checked_mul(60)else{return false};
        let Some(dt)=Utc.timestamp_opt(seconds,0).single()else{return false};
        let local=dt.with_timezone(&self.zone);
        let dom=self.day.has(local.day());let dow=self.weekday.has(local.weekday().num_days_from_sunday());
        let day=if self.day.wildcard||self.weekday.wildcard{dom&&dow}else{dom||dow};
        self.minute.has(local.minute())&&self.hour.has(local.hour())&&self.month.has(local.month())&&day
    }
}
#[derive(Clone,Copy,Default,Debug,Deserialize,Serialize,PartialEq,Eq)]
#[serde(rename_all="snake_case")]
pub enum Missed{#[default] Skip,Latest}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub struct Decision{pub cursor:i64,pub run:Option<i64>,pub missed:u32,pub scan_truncated:bool}
/// A caller must atomically persist cursor/claim before starting a job.
/// A crash between claim and spawn can lose a run: never silently replay
/// it as exactly-once. At most one slot is selected per evaluation.
pub fn evaluate(schedule:&Schedule,previous:Option<i64>,now:i64,missed:Missed)->Decision{
    let Some(previous)=previous else{return Decision{cursor:now,run:None,missed:0,scan_truncated:false}};
    if now<=previous{return Decision{cursor:previous,run:None,missed:0,scan_truncated:false}}
    let first=previous.saturating_add(1).max(now.saturating_sub(MAX_SCAN-1));
    let mut count=0u32;let mut last=None;
    for minute in first..=now{
        if schedule.matches(minute){count+=1;last=Some(minute);}
    }
    let run=match missed{Missed::Skip=>last.filter(|m|*m==now),Missed::Latest=>last};
    Decision{cursor:now,run,missed:count-u32::from(run.is_some()),scan_truncated:first>previous.saturating_add(1)}
}
#[cfg(test)]
mod tests{
    use super::*;
    fn minute(s:&str)->i64{chrono::DateTime::parse_from_rfc3339(s).unwrap().timestamp().div_euclid(60)}
    #[test]fn fields_ranges_steps_and_day_or(){
        let s=Schedule::parse("0,30 9-17/2 1 * 1","Asia/Tokyo").unwrap();
        assert!(s.matches(minute("2026-12-07T00:30:00Z"))); // Monday, 09:30 JST
        assert!(!s.matches(minute("2026-12-08T00:30:00Z")));
        assert!(s.matches(minute("2026-12-01T02:00:00Z"))); // first of month
        assert!(Schedule::parse("0 0 * * 7","UTC").unwrap().matches(minute("2026-12-06T00:00:00Z")));
        for bad in ["* * * *","60 * * * *","*/0 * * * *","* 5-2 * * *","* * * * 8","1/2 * * * *"]{assert!(Schedule::parse(bad,"UTC").is_err(),"{bad}");}
        assert!(Schedule::parse("* * * * *","bad/zone").is_err());
    }
    #[test]fn dst_calendar_semantics(){
        let s=Schedule::parse("30 2 * * *","Europe/Rome").unwrap();
        assert!(!s.matches(minute("2026-03-29T01:30:00Z"))); // spring gap
        assert!(s.matches(minute("2026-10-25T00:30:00Z"))); // repeated 02:30
        assert!(s.matches(minute("2026-10-25T01:30:00Z")));
    }
    #[test]fn restart_missed_and_rollback(){
        let s=Schedule::parse("*/5 * * * *","UTC").unwrap();
        assert_eq!(evaluate(&s,None,10,Missed::Latest).run,None);
        assert_eq!(evaluate(&s,Some(4),12,Missed::Latest),Decision{cursor:12,run:Some(10),missed:1,scan_truncated:false});
        assert_eq!(evaluate(&s,Some(4),12,Missed::Skip).run,None);
        assert_eq!(evaluate(&s,Some(12),10,Missed::Latest).cursor,12);
        assert_eq!(evaluate(&s,Some(12),12,Missed::Latest).run,None);
        assert!(evaluate(&s,Some(0),10000,Missed::Latest).scan_truncated);
    }
}
