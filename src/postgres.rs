//! Experimental native PostgreSQL session pool; not a PDO wire adapter.
//! Dedicated account/database, numeric loopback address, no remote plaintext.
//! A lease is exclusive. Only an explicitly and successfully reset lease
//! returns to the pool; cancellation, errors and dropped leases discard it.
use std::{fmt, net::SocketAddr, sync::{Arc,Mutex}, time::Duration};
use tokio::{sync::{Semaphore,OwnedSemaphorePermit},task::JoinHandle,time::timeout};
use tokio_postgres::{Client,Config,NoTls};

#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum PoolError { InvalidConfig, Saturated, Timeout, Backend, Reset }
impl fmt::Display for PoolError {
    fn fmt(&self,f:&mut fmt::Formatter<'_>)->fmt::Result{
        f.write_str(match self {Self::InvalidConfig=>"invalid PostgreSQL pool configuration",
            Self::Saturated=>"PostgreSQL pool admission limit reached",Self::Timeout=>"PostgreSQL pool deadline exceeded",
            Self::Backend=>"PostgreSQL backend unavailable",Self::Reset=>"PostgreSQL session reset failed"})
    }
}
impl std::error::Error for PoolError{}
struct Slot { client:Client, driver:JoinHandle<()> }
impl Drop for Slot {fn drop(&mut self){self.driver.abort();}}
struct Inner {
    config:Config, idle:Mutex<Vec<Slot>>, slots:Arc<Semaphore>,
    pending:Semaphore, deadline:Duration,
}
#[derive(Clone)]
pub struct Pool { inner:Arc<Inner> }
impl Pool {
    pub fn new(addr:SocketAddr,user:&str,password:&str,database:&str,max:usize,deadline:Duration)->Result<Self,PoolError>{
        if !addr.ip().is_loopback() || addr.port()==0 || user.is_empty() || database.is_empty()
            || password.is_empty() || !(1..=256).contains(&max) || deadline.is_zero() || deadline>Duration::from_secs(60){
            return Err(PoolError::InvalidConfig);
        }
        let mut config=Config::new();
        config.host(&addr.ip().to_string()).port(addr.port()).user(user).password(password).dbname(database);
        config.ssl_mode(tokio_postgres::config::SslMode::Disable);
        config.connect_timeout(deadline);
        Ok(Self{inner:Arc::new(Inner{config,idle:Mutex::new(Vec::new()),slots:Arc::new(Semaphore::new(max)),
            pending:Semaphore::new(max*8),deadline})})
    }
    pub async fn acquire(&self)->Result<Lease,PoolError>{
        let _pending=self.inner.pending.try_acquire().map_err(|_|PoolError::Saturated)?;
        let inner=self.inner.clone();
        timeout(inner.deadline,async {
            let permit=inner.slots.clone().acquire_owned().await.map_err(|_|PoolError::Backend)?;
            let slot=loop {
                let previous=inner.idle.lock().map_err(|_|PoolError::Backend)?.pop();
                match previous {
                    Some(s) if !s.client.is_closed() && !s.driver.is_finished()=>break s,
                    Some(_)=>continue,
                    None=>{
                        let (client,connection)=inner.config.connect(NoTls).await.map_err(|_|PoolError::Backend)?;
                        let driver=tokio::spawn(async move{let _=connection.await;});
                        break Slot{client,driver};
                    }
                }
            };
            Ok(Lease{inner:inner.clone(),slot:Some(slot),_permit:permit})
        }).await.map_err(|_|PoolError::Timeout)?
    }
}
pub struct Lease {inner:Arc<Inner>,slot:Option<Slot>,_permit:OwnedSemaphorePermit}
impl Lease {
    pub fn client(&self)->&Client {&self.slot.as_ref().expect("live lease").client}
    /// Trusted internal consumers must finish all queries/streams before release.
    /// DISCARD ALL cannot run in a transaction; use separate protocol commands.
    /// Any timeout/error/cancellation drops the physical connection.
    pub async fn release(mut self)->Result<(),PoolError>{
        let slot=self.slot.take().ok_or(PoolError::Reset)?;
        timeout(self.inner.deadline,async {
            slot.client.batch_execute("ROLLBACK").await.map_err(|_|PoolError::Reset)?;
            slot.client.batch_execute("DISCARD ALL").await.map_err(|_|PoolError::Reset)?;
            Ok::<_,PoolError>(())
        }).await.map_err(|_|PoolError::Timeout)??;
        if slot.client.is_closed() || slot.driver.is_finished(){return Err(PoolError::Reset)}
        self.inner.idle.lock().map_err(|_|PoolError::Reset)?.push(slot);
        Ok(())
    }
    pub fn discard(self) {drop(self);}
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_remote_and_invalid(){
        assert!(matches!(Pool::new("192.0.2.1:5432".parse().unwrap(),"u","p","d",2,Duration::from_secs(1)),Err(PoolError::InvalidConfig)));
        assert!(matches!(Pool::new("127.0.0.1:5432".parse().unwrap(),"u","p","d",0,Duration::from_secs(1)),Err(PoolError::InvalidConfig)));
    }
}
