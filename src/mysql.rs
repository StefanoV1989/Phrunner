//! Native MySQL connection manager, independent of Zend and PHP application state.
//!
//! A lease belongs to one logical client session for its entire lifetime.
//! Never multiplex a live session or transaction onto another connection.
//! mysql_async resets/rolls back connections before reusing them. The protocol
//! adapter must hold a lease until the client disconnects and invalidate it
//! on transport/protocol failure. No automatic replay of writes.
use mysql_async::{Conn, Opts, OptsBuilder, Pool, PoolConstraints, PoolOpts};
use std::{error::Error, fmt, sync::Arc, time::Duration};
use tokio::sync::Semaphore;

#[derive(Clone, Copy, Debug)]
pub struct PoolConfig {
    pub min: usize,
    pub max: usize,
    pub acquire_timeout: Duration,
    pub idle_ttl: Duration,
}
impl Default for PoolConfig {
    fn default() -> Self {
        Self { min: 2, max: 16, acquire_timeout: Duration::from_secs(5),
            idle_ttl: Duration::from_secs(60) }
    }
}

pub enum PoolError {
    InvalidConfig,
    InvalidUrl,
    CheckoutTimeout,
    Overloaded,
    Backend(mysql_async::Error),
}
impl fmt::Display for PoolError {
    fn fmt(&self,f:&mut fmt::Formatter<'_>)->fmt::Result {
        // Do not expose upstream URLs, credentials or database error text to clients.
        f.write_str(match self {
            Self::InvalidConfig=>"invalid MySQL pool configuration",
            Self::InvalidUrl=>"invalid MySQL connection URL",
            Self::Overloaded=>"MySQL pool admission limit reached",
            Self::CheckoutTimeout=>"MySQL pool checkout timed out",
            Self::Backend(_)=>"MySQL backend operation failed",
        })
    }
}
// Debug is also redacted: derived Debug would expose backend error text.
impl fmt::Debug for PoolError {
    fn fmt(&self,f:&mut fmt::Formatter<'_>)->fmt::Result { fmt::Display::fmt(self,f) }
}
impl Error for PoolError {}
impl From<mysql_async::Error> for PoolError {
    fn from(value:mysql_async::Error)->Self { Self::Backend(value) }
}

/// One manager per application/account/database configuration. Clones share
/// the same bounded physical pool. Instantiate on the long-lived Tokio runtime.
#[derive(Clone)]
pub struct ConnectionManager {
    pool: Pool,
    config: PoolConfig,
    admission: Arc<Semaphore>,
}
impl ConnectionManager {
    /// URL is trusted operator configuration, never user HTTP input.
    /// TLS settings must be supplied for remote production databases.
    pub fn new(url:&str,config:PoolConfig)->Result<Self,PoolError> {
        if config.max==0 || config.max>1024 || config.min>config.max ||
           config.acquire_timeout.is_zero() || config.idle_ttl.is_zero() {
            return Err(PoolError::InvalidConfig);
        }
        let opts=Opts::from_url(url).map_err(|_|PoolError::InvalidUrl)?;
        let constraints=PoolConstraints::new(config.min,config.max).ok_or(PoolError::InvalidConfig)?;
        let pool_opts=PoolOpts::default().with_constraints(constraints)
            .with_inactive_connection_ttl(config.idle_ttl)
            // Override even a URL with reset_connection=false.
            .with_reset_connection(true);
        let opts=OptsBuilder::from_opts(opts).pool_opts(pool_opts)
            .secure_auth(true).enable_cleartext_plugin(false);
        // Bound pending checkouts; physical connections remain bounded by PoolConstraints.
        // No unbounded queue of tasks waiting on a saturated DB.
        Ok(Self{pool:Pool::new(opts),config,admission:Arc::new(Semaphore::new(config.max.saturating_mul(8).max(64)))})
    }

    /// Open and hold the minimum number of physical connections, then return
    /// them to the shared pool. A failure prevents reporting readiness.
    pub async fn warmup(&self)->Result<(),PoolError> {
        let mut leases=Vec::with_capacity(self.config.min);
        for _ in 0..self.config.min { leases.push(self.acquire().await?); }
        drop(leases);
        Ok(())
    }

    /// Session affinity is ownership of this lease, not an untrusted SQL tag.
    pub async fn acquire(&self)->Result<SessionLease,PoolError> {
        let _permit=self.admission.try_acquire().map_err(|_|PoolError::Overloaded)?;
        let conn=tokio::time::timeout(self.config.acquire_timeout,self.pool.get_conn())
            .await.map_err(|_|PoolError::CheckoutTimeout)??;
        Ok(SessionLease { conn: Some(conn) })
    }

    /// Call after the server stops accepting requests and all leases finish.
    pub async fn shutdown(self)->Result<(),PoolError> {
        self.pool.disconnect().await?;
        Ok(())
    }
}

/// Not Clone: one session owns one backend connection. This is an internal
/// API; external PHP clients never receive a Rust connection object.
pub struct SessionLease { conn: Option<Conn> }
impl SessionLease {
    pub fn connection(&mut self)->&mut Conn {
        self.conn.as_mut().expect("live session lease")
    }
    /// Explicitly close an uncertain/broken session rather than reuse it.
    /// Do not retry a potentially executed write.
    pub async fn discard(mut self)->Result<(),PoolError> {
        if let Some(conn)=self.conn.take() { conn.disconnect().await?; }
        Ok(())
    }
}
impl Drop for SessionLease {
    fn drop(&mut self) {
        if let Some(mut conn)=self.conn.take() {
            // Defense in depth: force reset even if a caller changed the setting.
            conn.reset_connection(true);
            drop(conn);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_invalid_config_without_connecting() {
        let config=PoolConfig{min:2,max:1,..PoolConfig::default()};
        assert!(matches!(ConnectionManager::new("mysql://u:p@localhost/db",config),Err(PoolError::InvalidConfig)));
        assert!(matches!(ConnectionManager::new("not a mysql URL",PoolConfig::default()),Err(PoolError::InvalidUrl)));
    }
}
