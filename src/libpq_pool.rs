//! Exclusive libpq handle ownership. Each profile owns physical sessions,
//! including in-flight connect/reset. No SQL or C pointers dereferenced here.
use std::{collections::HashMap,sync::{Arc,Condvar,Mutex,OnceLock,atomic::{AtomicBool,Ordering}},thread::{self,JoinHandle},time::{Duration,Instant}};
#[derive(Default)]
struct State {
    idle:Vec<(usize,Instant)>,active:HashMap<usize,bool>,total:usize,
    created:u64,reused:u64,reset:u64,discarded:u64,saturated:u64,expired:u64,
}
struct Pool{max:usize,ttl:Duration,state:Mutex<State>,ready:Condvar}
static POOLS:OnceLock<Mutex<Vec<Arc<Pool>>>>=OnceLock::new();
static STOP:AtomicBool=AtomicBool::new(false);
static REAPER:Mutex<Option<JoinHandle<()>>>=Mutex::new(None);
fn registry()->&'static Mutex<Vec<Arc<Pool>>>{POOLS.get_or_init(||Mutex::new(Vec::new()))}
fn pool(id:usize)->Option<Arc<Pool>>{registry().lock().ok()?.get(id.checked_sub(1)?).cloned()}
fn all()->Vec<Arc<Pool>>{POOLS.get().and_then(|p|p.lock().ok().map(|v|v.clone())).unwrap_or_default()}
#[no_mangle] pub extern "C" fn pr_pg_configure(id:usize,max:usize,idle_seconds:usize)->i32{
    if !(1..=16).contains(&id)||!(1..=256).contains(&max)||!(1..=3600).contains(&idle_seconds){return 0}
    let Ok(mut pools)=registry().lock()else{return 0};
    if id!=pools.len()+1{return 0}
    pools.push(Arc::new(Pool{max,ttl:Duration::from_secs(idle_seconds as u64),state:Mutex::new(State::default()),ready:Condvar::new()}));1
}
extern "C"{fn pr_pg_close_physical(conn:usize);}
fn expire(p:&Pool,s:&mut State){
    // Keep capacity counted until physical close completes. No concurrent
    // checkout can create a replacement before destruction of this socket.
    let before=s.idle.len();
    s.idle.retain(|(conn,since)|{if since.elapsed()>=p.ttl{unsafe{pr_pg_close_physical(*conn)};false}else{true}});
    let n=before-s.idle.len();s.total-=n;s.expired+=n as u64;if n>0{p.ready.notify_all();}
}
pub fn start_reaper()->std::io::Result<()>{
    let pools=all();if pools.is_empty()||!phrunner::db_profiles::multi(){return Ok(())}
    let mut slot=REAPER.lock().map_err(|_|std::io::Error::other("PG reaper lock"))?;
    if slot.is_some(){return Err(std::io::Error::other("PG reaper already started"))}
    STOP.store(false,Ordering::Release);
    *slot=Some(thread::Builder::new().name("saker-pg-idle".into()).spawn(move||{
        while !STOP.load(Ordering::Acquire){
            thread::park_timeout(Duration::from_secs(1));
            if STOP.load(Ordering::Acquire){break}
            for p in &pools{if let Ok(mut s)=p.state.lock(){expire(p,&mut s);}}
        }
    })?);Ok(())
}
#[no_mangle] pub unsafe extern "C" fn pr_pg_checkout(id:usize,out:*mut usize)->i32{
    if out.is_null(){return 0}
    let Some(p)=pool(id)else{return 0};
    let deadline=Instant::now()+Duration::from_secs(3);
    let Ok(mut s)=p.state.lock()else{return 0};
    loop{
        expire(&p,&mut s);
        if let Some((conn,_))=s.idle.pop(){s.active.insert(conn,false);*out=conn;return 2}
        if s.total<p.max{s.total+=1;return 1}
        let left=deadline.saturating_duration_since(Instant::now());
        if left.is_zero(){s.saturated+=1;return 0}
        let Ok((next,_))=p.ready.wait_timeout(s,left)else{return 0};s=next;
    }
}
#[no_mangle] pub extern "C" fn pr_pg_new_done(id:usize,conn:usize){
    if let Some(p)=pool(id){if let Ok(mut s)=p.state.lock(){
        if conn==0{s.total-=1;p.ready.notify_one()}else{s.active.insert(conn,false);s.created+=1}
    }}
}
#[no_mangle] pub extern "C" fn pr_pg_reused(id:usize){if let Some(p)=pool(id){if let Ok(mut s)=p.state.lock(){s.reused+=1;}}}
#[no_mangle] pub extern "C" fn pr_pg_taint(conn:usize){
    for p in all(){if let Ok(mut s)=p.state.lock(){if let Some(v)=s.active.get_mut(&conn){*v=true;return}}}
}
// Positive ID = clean owned lease; negative ID = tainted owned lease.
// Zero = ordinary nonpooled handle. The caller retains the ID through reset,
// even when the physical pointer has already been destroyed.
#[no_mangle] pub extern "C" fn pr_pg_begin_release(conn:usize)->i32{
    for (i,p) in all().into_iter().enumerate(){
        if let Ok(mut s)=p.state.lock(){if let Some(taint)=s.active.remove(&conn){let id=(i+1) as i32;return if taint{-id}else{id}}}
    }0
}
#[no_mangle] pub extern "C" fn pr_pg_return(id:usize,conn:usize){
    if let Some(p)=pool(id){if let Ok(mut s)=p.state.lock(){
        if conn==0{s.total-=1;s.discarded+=1}else{s.idle.push((conn,Instant::now()));s.reset+=1}
        p.ready.notify_one();
    }}
}
pub fn shutdown(){
    STOP.store(true,Ordering::Release);
    if let Ok(mut reaper)=REAPER.lock(){if let Some(t)=reaper.take(){t.thread().unpark();let _=t.join();}}
    for (i,p) in all().iter().enumerate(){if let Ok(mut s)=p.state.lock(){
        let idle=std::mem::take(&mut s.idle);
        for (conn,_) in idle{unsafe{pr_pg_close_physical(conn)};s.total-=1;}
        if phprunner::db_profiles::multi(){eprintln!("POSTGRES_LIBPQ_POOL_PROFILE index={}",i+1);}
        eprintln!("POSTGRES_LIBPQ_POOL_STATS created={} reused={} reset={} discarded={} saturated={} drained={}",s.created,s.reused,s.reset,s.discarded,s.saturated,s.total==0&&s.active.is_empty());
        eprintln!("POSTGRES_LIBPQ_POOL_EXPIRED {}",s.expired);
    }}
}
