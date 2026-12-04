//! Real MySQL integration tests. CI supplies a disposable, isolated database.
//! Never run with a production schema or account.
use mysql_async::prelude::Queryable;
use phrunner::mysql::{ConnectionManager,PoolConfig,PoolError};
use std::{collections::HashSet,time::{Duration,Instant}};

#[tokio::test(flavor="multi_thread",worker_threads=4)]
#[ignore = "requires disposable MySQL test database and PHRUNNER_TEST_MYSQL_URL"]
async fn mysql_pool_lifecycle() {
    let url=std::env::var("PHRUNNER_TEST_MYSQL_URL").expect("test database URL required");
    let cfg=PoolConfig{min:1,max:1,acquire_timeout:Duration::from_millis(500),..PoolConfig::default()};
    let pool=ConnectionManager::new(&url,cfg).unwrap();
    pool.warmup().await.unwrap();
    let mut first=pool.acquire().await.unwrap();
    let conn=first.connection();
    let id:u64=conn.query_first("SELECT CONNECTION_ID()").await.unwrap().unwrap();
    conn.query_drop("DROP TABLE IF EXISTS phrunner_pool_test").await.unwrap();
    conn.query_drop("CREATE TABLE phrunner_pool_test (id INT PRIMARY KEY, value VARCHAR(64)) ENGINE=InnoDB").await.unwrap();
    conn.query_drop("SET @phrunner_private = 'first-session-secret'").await.unwrap();
    conn.query_drop("CREATE TEMPORARY TABLE phrunner_private_temp (id INT)").await.unwrap();
    conn.query_drop("START TRANSACTION").await.unwrap();
    conn.exec_drop("INSERT INTO phrunner_pool_test VALUES (?,?)",(1,"uncommitted")).await.unwrap();
    let inside: u64=conn.query_first("SELECT COUNT(*) FROM phrunner_pool_test").await.unwrap().unwrap();
    assert_eq!(inside,1);
    assert!(matches!(pool.acquire().await,Err(PoolError::CheckoutTimeout)));
    // Disconnect logical client with an open transaction and session state.
    drop(first);
    let mut second=pool.acquire().await.unwrap();
    let conn=second.connection();
    let id2:u64=conn.query_first("SELECT CONNECTION_ID()").await.unwrap().unwrap();
    assert_eq!(id,id2,"expected physical connection reuse");
    let var:Option<String>=conn.query_first::<Option<String>,_>("SELECT @phrunner_private").await.unwrap().unwrap();
    assert_eq!(var,None);
    assert!(conn.query_drop("SELECT * FROM phrunner_private_temp").await.is_err(),"temporary table leaked");
    let count:u64=conn.query_first("SELECT COUNT(*) FROM phrunner_pool_test").await.unwrap().unwrap();
    assert_eq!(count,0,"uncommitted data leaked");
    conn.query_drop("START TRANSACTION").await.unwrap();
    conn.exec_drop("INSERT INTO phrunner_pool_test VALUES (?,?)",(2,"committed")).await.unwrap();
    conn.query_drop("COMMIT").await.unwrap();
    drop(second);
    let mut third=pool.acquire().await.unwrap();
    let row:(i32,String)=third.connection().exec_first("SELECT id,value FROM phrunner_pool_test WHERE id=?",(2,)).await.unwrap().unwrap();
    assert_eq!(row,(2,"committed".into()));
    third.connection().exec_drop("UPDATE phrunner_pool_test SET value=? WHERE id=?",("updated",2)).await.unwrap();
    let value:String=third.connection().exec_first("SELECT value FROM phrunner_pool_test WHERE id=?",(2,)).await.unwrap().unwrap();
    assert_eq!(value,"updated");
    third.connection().exec_drop("DELETE FROM phrunner_pool_test WHERE id=?",(2,)).await.unwrap();
    third.connection().query_drop("DROP TABLE phrunner_pool_test").await.unwrap();
    third.discard().await.unwrap();
    // A discarded physical connection must not be reused.
    let mut fourth=pool.acquire().await.unwrap();
    let new_id:u64=fourth.connection().query_first("SELECT CONNECTION_ID()").await.unwrap().unwrap();
    assert_ne!(new_id,id);
    drop(fourth);
    pool.shutdown().await.unwrap();

    let cfg=PoolConfig{min:4,max:4,acquire_timeout:Duration::from_secs(10),..PoolConfig::default()};
    let pool=ConnectionManager::new(&url,cfg).unwrap();
    pool.warmup().await.unwrap();
    let start=Instant::now();
    let mut tasks=Vec::new();
    for client in 0..32u64 {
        let pool=pool.clone();
        tasks.push(tokio::spawn(async move {
            let mut ids=HashSet::new();
            for round in 0..25u64 {
                let mut lease=pool.acquire().await.unwrap();
                let c=lease.connection();
                let result:(u64,u64)=c.exec_first("SELECT CONNECTION_ID(), CAST(? AS UNSIGNED)",(client*100+round,)).await.unwrap().unwrap();
                assert_eq!(result.1,client*100+round);
                ids.insert(result.0);
                drop(lease);
            }
            ids
        }));
    }
    let mut ids=HashSet::new();
    for task in tasks { ids.extend(task.await.unwrap()); }
    assert!(ids.len()<=4 && !ids.is_empty(),"pool exceeded physical connection limit: {ids:?}");
    let elapsed=start.elapsed().as_secs_f64();
    println!("MYSQL_POOL_OK sessions=800 physical_connections={} elapsed_s={elapsed:.3} sessions_per_s={:.2}",ids.len(),800.0/elapsed);
    pool.shutdown().await.unwrap();
}
