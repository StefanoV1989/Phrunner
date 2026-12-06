//! Exclusive libpq handle ownership. No SQL or C pointers dereferenced here.
//! A slot remains counted during connect/reset/physical close.
use std::{collections::HashMap,sync::{Condvar,Mutex,OnceLock},time::{Duration,Instant}};
#[derive(Default)]
struct State {
    idle:Vec<(usize,Instant)>, active:HashMap<usize,bool>, total:usize,
    created:u64,reused:u64,reset:u64,discarded:u64,saturated:u64,expired:u64,
}
struct Pool { max:usize,state:Mutex<State>,ready:Condvar }
static POOL:OnceLock<Pool>=OnceLock::new();
fn pool()->Option<&'static Pool>{POOL.get()}
#[no_mangle] pub extern "C" fn pr_pg_configure(max:usize)->i32{
    if !(1..=256).contains(&max){return 0}
    POOL.get_or_init(||Pool{max,state:Mutex::new(State::default()),ready:Condvar::new()});
    1
}
extern "C" {fn pr_pg_close_physical(conn:usize);}
#[no_mangle] pub unsafe extern "C" fn pr_pg_checkout(out:*mut usize)->i32{
    let Some(p)=pool() else{return 0};
    let deadline=Instant::now()+Duration::from_secs(3);
    let mut s=p.state.lock().unwrap();
    loop {
        if let Some((conn,since))=s.idle.pop(){
            if since.elapsed()>Duration::from_secs(60){
                drop(s);pr_pg_close_physical(conn);s=p.state.lock().unwrap();
                s.total-=1;s.expired+=1;p.ready.notify_one();continue
            }
            s.active.insert(conn,false);*out=conn;return 2
        }
        if s.total<p.max{s.total+=1;return 1}
        let left=deadline.saturating_duration_since(Instant::now());
        if left.is_zero(){s.saturated+=1;return 0}
        s=p.ready.wait_timeout(s,left).unwrap().0;
    }
}
#[no_mangle] pub extern "C" fn pr_pg_new_done(conn:usize){
    let p=pool().unwrap();let mut s=p.state.lock().unwrap();
    if conn==0{s.total-=1;p.ready.notify_one()}else{s.active.insert(conn,false);s.created+=1}
}
#[no_mangle] pub extern "C" fn pr_pg_reused(){let p=pool().unwrap();p.state.lock().unwrap().reused+=1;}
#[no_mangle] pub extern "C" fn pr_pg_taint(conn:usize){
    if let Some(p)=pool(){if let Some(v)=p.state.lock().unwrap().active.get_mut(&conn){*v=true}}
}
#[no_mangle] pub extern "C" fn pr_pg_begin_release(conn:usize)->i32{
    pool().and_then(|p|p.state.lock().unwrap().active.remove(&conn)).map(|v|if v{2}else{1}).unwrap_or(0)
}
#[no_mangle] pub extern "C" fn pr_pg_return(conn:usize){
    let p=pool().unwrap();let mut s=p.state.lock().unwrap();
    if conn==0{s.total-=1;s.discarded+=1}else{s.idle.push((conn,Instant::now()));s.reset+=1}
    p.ready.notify_one();
}
pub fn shutdown(){
    if let Some(p)=pool(){
        let mut s=p.state.lock().unwrap();
        let idle=std::mem::take(&mut s.idle);
        for (conn,_) in idle{unsafe{pr_pg_close_physical(conn)};s.total-=1;}
        eprintln!("POSTGRES_LIBPQ_POOL_STATS created={} reused={} reset={} discarded={} saturated={} drained={}",s.created,s.reused,s.reset,s.discarded,s.saturated,s.total==0&&s.active.is_empty());
        eprintln!("POSTGRES_LIBPQ_POOL_EXPIRED {}",s.expired);
    }
}
