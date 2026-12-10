//! Opt-in HTTP/2 SETTINGS cap; standard Axum path remains unchanged otherwise.
use axum::{body::Body,extract::ConnectInfo,serve::Listener,Router};
use hyper::service::service_fn;
use hyper_util::{rt::{TokioExecutor,TokioIo,TokioTimer},server::conn::auto::Builder};
use std::{io,time::Duration};
use tokio::{sync::watch,task::JoinSet};
use tower::ServiceExt;
const MAX_CONNECTIONS:usize=4096;
pub async fn serve<L,C,F,S>(mut listener:L,router:Router,identity:F,max_streams:u32,shutdown:S)->io::Result<()>
where L:Listener,L::Io:Send+'static,C:Clone+Send+Sync+'static,F:Fn(L::Addr)->C,
    S:std::future::Future<Output=()>{
    let (stop,rx)=watch::channel(false);
    let mut tasks=JoinSet::new();
    tokio::pin!(shutdown);
    loop{
        tokio::select!{
            biased;
            _=&mut shutdown=>break,
            _=tasks.join_next(),if !tasks.is_empty()=>{},
            (io,addr)=listener.accept(),if tasks.len()<MAX_CONNECTIONS=>{
                let router=router.clone();let peer=identity(addr);let mut stop=rx.clone();
                tasks.spawn(async move{
                    let mut builder=Builder::new(TokioExecutor::new());
                    builder.http1().timer(TokioTimer::new()).header_read_timeout(Duration::from_secs(30));
                    builder.http2().max_concurrent_streams(max_streams);
                    let svc=service_fn(move|req:hyper::Request<hyper::body::Incoming>|{
                        let router=router.clone();let peer=peer.clone();
                        async move{
                            let mut req=req.map(Body::new);
                            req.extensions_mut().insert(ConnectInfo(peer));
                            router.oneshot(req).await
                        }
                    });
                    let conn=builder.serve_connection_with_upgrades(TokioIo::new(io),svc);
                    tokio::pin!(conn);
                    let stopping=*stop.borrow();
                    if stopping{
                        conn.as_mut().graceful_shutdown();
                        let _=tokio::time::timeout(Duration::from_secs(30),conn).await;
                    }else{
                        tokio::select!{
                            _=&mut conn=>{},
                            _=stop.changed()=>{
                                conn.as_mut().graceful_shutdown();
                                let _=tokio::time::timeout(Duration::from_secs(30),conn).await;
                            }
                        }
                    }
                });
            }
        }
    }
    drop(listener);let _=stop.send(true);
    if tokio::time::timeout(Duration::from_secs(31),async{while tasks.join_next().await.is_some(){}}).await.is_err(){tasks.abort_all();}
    Ok(())
}
