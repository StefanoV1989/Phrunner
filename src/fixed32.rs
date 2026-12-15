//! Actual main-router Job -> independent Zend slot gate, not a default runtime.
//! One owner OS thread; copied SAPI response; explicit timer suspension only.
use super::*;
use isekai_fixed32_readiness as broker;
use std::os::fd::{AsRawFd,FromRawFd,OwnedFd};
const CAP:usize=32;
extern "C"{
    fn pr_fixed32_compatible(warm:i32,accelerator:i32)->i32;
    fn pr_fixed32_warm_prewarm(id:i32,path:*const c_char,generation:u64)->i32;
    fn pr_fixed32_warm_begin(id:i32,req:*const NativeRequest,res:*mut NativeResponse,path:*const c_char,generation:u64)->i32;
    fn pr_fixed32_warm_resume(id:i32,cancel:i32)->i32;
    fn pr_fixed32_warm_end(id:i32)->i32;
    fn pr_fixed32_warm_dirty(id:i32)->i32;
    fn pr_fixed32_warm_clean(id:i32)->i32;
    fn pr_fixed32_warm_shutdown();
    fn pr_fixed32_root_init()->i32;
    fn pr_fixed32_begin(id:i32,req:*const NativeRequest,res:*mut NativeResponse)->i32;
    fn pr_fixed32_resume(id:i32,cancel:i32)->i32;
    fn pr_fixed32_end(id:i32)->i32;
    fn pr_fixed32_root_shutdown();
}
pub fn compatible(warm:bool,accelerator:bool)->bool{unsafe{pr_fixed32_compatible(i32::from(warm),i32::from(accelerator))!=0}}
struct Frame {
    // HTTP admission belongs to the live request/response, not to a dirty
    // Zend context. The dirty FIFO is independently bounded by slot count.
    job:Option<Job>,
    request_body:Bytes,
    script:Arc<Script>,
    telemetry:Option<(Arc<telemetry::Log>,Arc<str>)>,
    // Buffers and all pointed-to fields remain allocated until native end.
    scratch:MarshalScratch,
    request:NativeRequest,
    response:NativeResponse,
    timer:Option<OwnedFd>,
    ticket:u64,
    generation:u64,
}
impl Frame{
    fn new(job:Job)->Box<Self>{
        let mut f=Box::new(Self{request_body:job.body.clone(),script:job.script.clone(),
            telemetry:job.telemetry.clone(),job:Some(job),scratch:MarshalScratch::default(),
            request:NativeRequest{method:std::ptr::null(),uri:std::ptr::null(),query:std::ptr::null(),script:std::ptr::null(),
            content_type:std::ptr::null(),cookie:std::ptr::null(),authorization:std::ptr::null(),body:std::ptr::null(),body_len:0,
            vars:std::ptr::null(),vars_len:0,profile:0,proto_num:0,stream:std::ptr::null_mut(),diagnostic_mode:0},
            response:NativeResponse::default(),timer:None,ticket:0,generation:0});
        let j=f.job.as_ref().unwrap();let scratch=&mut f.scratch;
        let fields=[&j.method,&j.uri,&j.query,&j.content_type,&j.cookie,&j.authorization];
        let size=fields.iter().map(|s|s.len()+1).sum::<usize>()+j.vars.iter().map(|(k,v)|k.len()+v.len()+2).sum::<usize>();
        scratch.bytes.reserve(size);scratch.vars.reserve(j.vars.len());
        let [method,uri,query,content_type,cookie,authorization]=fields.map(|s|push_c(&mut scratch.bytes,s));
        for(k,v) in &j.vars{scratch.vars.push(Var{name:push_c(&mut scratch.bytes,k),value:push_c(&mut scratch.bytes,v)});}
        f.request=NativeRequest{method,uri,query,script:f.script.native.as_ptr(),content_type,cookie,authorization,
            body:f.request_body.as_ptr(),body_len:f.request_body.len(),vars:scratch.vars.as_ptr(),vars_len:scratch.vars.len(),
            profile:0,proto_num:j.proto_num,stream:std::ptr::null_mut(),diagnostic_mode:j.telemetry.as_ref().map_or(0,|(log,_)|log.diagnostic_mode())};
        f
    }
    fn closed(&self)->bool{self.job.as_ref().and_then(|j|j.reply.as_ref()).is_none_or(|r|r.is_closed())}
    fn arm(&mut self,id:usize,generations:&mut [u64;CAP],wait:i32){
        assert!((1..=2000).contains(&wait)&&self.timer.is_none());
        generations[id]=generations[id].checked_add(1).expect("operation generation exhausted");
        self.generation=generations[id];
        let fd=unsafe{libc::timerfd_create(libc::CLOCK_MONOTONIC,libc::TFD_CLOEXEC|libc::TFD_NONBLOCK)};
        assert!(fd>=0);
        let fd=unsafe{OwnedFd::from_raw_fd(fd)};
        let ts=libc::itimerspec{it_interval:libc::timespec{tv_sec:0,tv_nsec:0},
            it_value:libc::timespec{tv_sec:(wait/1000) as _,tv_nsec:((wait%1000)*1_000_000) as _}};
        assert_eq!(unsafe{libc::timerfd_settime(fd.as_raw_fd(),0,&ts,std::ptr::null_mut())},0);
        self.ticket=broker::isekai_ready_submit(id as u32,self.generation,fd.as_raw_fd(),5000);
        assert_ne!(self.ticket,0);self.timer=Some(fd);
    }
    fn complete(mut self:Box<Self>,id:usize,abandoned:bool,warm:bool){
        assert!(self.timer.is_none());
        let rc=unsafe{if warm{pr_fixed32_warm_end(id as i32)}else{pr_fixed32_end(id as i32)}};
        self.publish(rc,abandoned);
        self.dispose();
    }
    fn dispose(&mut self){
        unsafe{pr_free(&mut self.response)};
        self.scratch.bytes.fill(0);self.scratch.vars.clear();
    }
    fn publish(&mut self,rc:i32,abandoned:bool){
        let mut job=self.job.take().expect("response published twice");
        let out=&mut self.response;
        let status=StatusCode::from_u16(out.status as u16).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
        let body=copy_bytes(out.body,out.body_len);let headers=copy_bytes(out.headers,out.headers_len);
        if let Some((log,request_id))=&job.telemetry{
            if out.diagnostic_count!=0{log.php_diagnostics(request_id,out.diagnostic_count);}
            if out.execution_failed!=0||rc!=0{log.runtime("php_execution_failed",Some(request_id));}
        }
        if abandoned{return}
        let body_len=body.len();
        let mut r=if rc!=0{plain(StatusCode::INTERNAL_SERVER_ERROR,"PHP response exceeded limit")}
            else{response_headers(status,&headers,admitted_body(body,job._admission.clone()))};
        if rc==0&&job.method=="HEAD"&&!status.is_informational()&&status!=StatusCode::NO_CONTENT&&status!=StatusCode::NOT_MODIFIED{
            r.headers_mut().insert(header::CONTENT_LENGTH,HeaderValue::from_str(&body_len.to_string()).unwrap());
        }
        if let Some(tx)=job.reply.take(){let _=tx.send(r);}
        // Drop Job here. The HTTP body retains the permit until the final
        // Bytes owner drops; only the native buffers remain in the dirty FIFO.
    }
}
// Coordinated owner-local cleaner. An owner can clean only its own Zend
// contexts; other owners continue executing on their respective OS threads.
// The global lease is a scheduling preference, never an isolation bypass.
static CLEANER_LEASE:std::sync::atomic::AtomicBool=std::sync::atomic::AtomicBool::new(false);
static ACTIVE_EXECUTIONS:AtomicU64=AtomicU64::new(0);
static ACTIVE_CLEANUPS:AtomicU64=AtomicU64::new(0);
// Owner-local FIFO cleaner. No migration of Zend heap or TSRM.
fn run_deferred_sync(rx:crossbeam_channel::Receiver<Job>,p:&Persistent,owner:usize,accelerator:bool,capacity:usize){
    use std::collections::VecDeque;
    let mut dirty:VecDeque<(usize,Box<Frame>)>=VecDeque::with_capacity(capacity);
    let mut occupied=[false;CAP];
    let immediate=std::env::var("ISEKAI_IMMEDIATE_CLEANER").as_deref()==Ok("1");
    let proactive=std::env::var("ISEKAI_PROACTIVE_CLEANER").as_deref()==Ok("1");
    assert!(!immediate||proactive,"immediate cleaner requires overlap instrumentation");
    let high=(capacity*3/4).max(1);
    let low=capacity/4;
    let(mut batches,mut proactive_cleaned,mut overlaps)=(0u64,0u64,0u64);
    let(mut next,mut peak)=(0usize,0usize);
    let(mut admitted,mut completed,mut abandoned,mut deferred,mut cleaned,mut pressure)=(0u64,0u64,0u64,0u64,0u64,0u64);
    let clean=|id:usize,mut f:Box<Frame>|->bool{
        if proactive{ACTIVE_CLEANUPS.fetch_add(1,Ordering::SeqCst);}
        let overlap=proactive&&ACTIVE_EXECUTIONS.load(Ordering::SeqCst)>0;
        let rc=unsafe{pr_fixed32_warm_clean(id as i32)};
        if proactive{ACTIVE_CLEANUPS.fetch_sub(1,Ordering::SeqCst);}
        assert_eq!(unsafe{pr_fixed32_warm_end(id as i32)},rc);
        if rc!=0 {
            if let Some((log,request_id))=&f.telemetry{log.runtime("php_execution_failed",Some(request_id));}
        }
        assert!(f.job.is_none(),"dirty slot retained HTTP admission");
        f.dispose();
        overlap
    };
    loop{
        // Start cleaning before every slot is dirty. Other owners continue
        // draining the shared HTTP queue. Bound the batch and reserve clean
        // slots; at hard saturation the original oldest-first fallback stays.
        // Immediate policy: response was already copied/published. Do
        // not wait for another request, threshold, or global batch lease.
        // Never select a different owner's Zend heap.
        if immediate{
            while let Some((id,f))=dirty.pop_front(){
                batches+=1;overlaps+=u64::from(clean(id,f));occupied[id]=false;
                cleaned+=1;proactive_cleaned+=1;
            }
        }else if proactive&&dirty.len()>=high&&CLEANER_LEASE.compare_exchange(false,true,Ordering::AcqRel,Ordering::Relaxed).is_ok(){
            batches+=1;
            while dirty.len()>low{
                let(id,f)=dirty.pop_front().unwrap();
                overlaps+=u64::from(clean(id,f));occupied[id]=false;
                cleaned+=1;proactive_cleaned+=1;
            }
            CLEANER_LEASE.store(false,Ordering::Release);
        }
        let job=match rx.try_recv(){
            Ok(j)=>Some(j),
            Err(crossbeam_channel::TryRecvError::Empty)=>{
                if let Some((id,f))=dirty.pop_front(){
                    overlaps+=u64::from(clean(id,f));occupied[id]=false;cleaned+=1;continue
                }
                rx.recv().ok()
            },
            Err(crossbeam_channel::TryRecvError::Disconnected)=>None,
        };
        let Some(job)=job else{break};
        if job.reply.as_ref().is_none_or(|r|r.is_closed()){continue}
        let generation=match p.generation(){
            Ok(g) if !accelerator||g==1=>g,
            Ok(_)=>{
                if let Some(tx)=job.reply{let _=tx.send(plain(StatusCode::SERVICE_UNAVAILABLE,"Immutable accelerator generation changed; restart required"));}
                continue
            },
            Err(_)=>{
                if let Some(tx)=job.reply{let _=tx.send(plain(StatusCode::SERVICE_UNAVAILABLE,"Persistent generation unavailable"));}
                continue
            }
        };
        let id=match (0..capacity).map(|i|(next+i)%capacity).find(|&i|!occupied[i]){
            Some(id)=>id,
            None=>{
                let(id,f)=dirty.pop_front().expect("all slots occupied without dirty owner");
                overlaps+=u64::from(clean(id,f));occupied[id]=false;cleaned+=1;pressure+=1;id
            }
        };
        next=(id+1)%capacity;
        let mut f=Frame::new(job);admitted+=1;
        if proactive{ACTIVE_EXECUTIONS.fetch_add(1,Ordering::SeqCst);}
        let wait=unsafe{pr_fixed32_warm_begin(id as i32,&f.request,&mut f.response,p.bootstrap.as_ptr(),generation)};
        if proactive{ACTIVE_EXECUTIONS.fetch_sub(1,Ordering::SeqCst);}
        assert_eq!(wait,0,"deferred cleaner requires synchronous dispatch");
        let cancelled=f.closed();
        if unsafe{pr_fixed32_warm_dirty(id as i32)}!=0 {
            occupied[id]=true;deferred+=1;
            f.publish(0,cancelled);
            dirty.push_back((id,f));
            peak=peak.max(dirty.len());
        }else{f.complete(id,cancelled,true);}
        if cancelled{abandoned+=1}else{completed+=1}
    }
    while let Some((id,f))=dirty.pop_front(){overlaps+=u64::from(clean(id,f));occupied[id]=false;cleaned+=1;}
    assert!(occupied.iter().all(|x|!*x));
    assert_eq!(admitted,completed+abandoned);assert_eq!(deferred,cleaned);
    if immediate{
        assert!(peak<=1&&pressure==0&&proactive_cleaned==deferred,"immediate cleanup invariant");
    }
    if proactive{
        println!("ISEKAI_PROACTIVE_CLEANER_DRAINED owner={owner} batches={batches} proactive_cleaned={proactive_cleaned} overlaps={overlaps}");
    }
    println!("ISEKAI_DEFERRED_CLEANUP_DRAINED owner={owner} deferred={deferred} cleaned={cleaned} pressure={pressure} peak_dirty={peak}");
    println!("ISEKAI_WARM_FIXED32_DRAINED admitted={admitted} completed={completed} abandoned={abandoned} peak={peak} owner={owner}");
}
pub fn run(rx:crossbeam_channel::Receiver<Job>,ready:std::sync::mpsc::SyncSender<()>,persistent:Option<Arc<Persistent>>,owner:usize,accelerator:bool,settings:Option<config::IsekaiConfig>){
    let warm=persistent.is_some();
    let capacity=settings.map_or(CAP,|v|v.count);
    let prewarm=settings.map_or(0,|v|v.prewarm_count());
    let adaptive=warm&&settings.map_or_else(||std::env::var("SAKER_ISEKAI_ADAPTIVE").as_deref()==Ok("1"),|v|v.adaptive);
    assert!((1..=CAP).contains(&capacity)&&prewarm<=capacity&&(!settings.is_some()||warm));
    assert!(persistent.as_ref().is_none_or(|p|!p.auto));
    // Any unexpected native or Rust failure must not leave live detached
    // request state in a running process. The caller also checks worker join.
    struct FailClosed;
    impl Drop for FailClosed{fn drop(&mut self){if std::thread::panicking(){std::process::abort()}}}
    let _guard=FailClosed;
    assert_eq!(unsafe{pr_fixed32_root_init()},1);
    assert_eq!(broker::isekai_ready_init(),1);
    if prewarm>0{
        let p=persistent.as_ref().expect("Isekai prewarm requires native Warm");
        let generation=p.generation().expect("Isekai generation unavailable before startup");
        assert!(!accelerator||generation==1,"immutable Isekai generation changed during startup");
        for id in 0..prewarm{
            assert_eq!(unsafe{pr_fixed32_warm_prewarm(id as i32,p.bootstrap.as_ptr(),generation)},1,"Isekai prewarm failed");
        }
        assert_eq!(p.generation().ok(),Some(generation),"deployment changed during Isekai prewarm");
        println!("ISEKAI_PREWARM_READY owner={owner} isekai={prewarm} capacity={capacity}");
    }
    if warm{println!("ISEKAI_WARM_FIXED32_READY capacity={capacity} dispatch=concurrent owner={owner}");}
    else{println!("SAKER_FIXED32_MAIN_READY capacity=32 owner={owner}");}
    let deferred=std::env::var("ISEKAI_DEFERRED_CLEANUP").as_deref()==Ok("1");
    if deferred{
        assert!(warm&&std::env::var("SAKER_ISEKAI_SYNC_ONLY").as_deref()==Ok("1")&&prewarm==capacity,"deferred cleanup requires fully prewarmed synchronous Warm");
    }
    ready.send(()).unwrap();
    if deferred{
        run_deferred_sync(rx,persistent.as_ref().unwrap(),owner,accelerator,capacity);
        assert_eq!(broker::isekai_ready_pending(),0);assert_eq!(broker::isekai_ready_shutdown(),1);
        unsafe{pr_fixed32_warm_shutdown()};
        return
    }
    let mut slots:[Option<Box<Frame>>;CAP]=std::array::from_fn(|_|None);
    let mut generations=[0u64;CAP];let mut closed=false;let mut next=0usize;
    if adaptive{println!("ISEKAI_ADAPTIVE_READY owner={owner} max_isekai={capacity}");}
    let(mut admitted,mut completed,mut abandoned,mut peak)=(0u64,0u64,0u64,0usize);
    loop{
        for id in 0..capacity{
            if slots[id].as_ref().is_some_and(|f|f.closed()){
                let mut f=slots[id].take().unwrap();
                assert_eq!(broker::isekai_ready_cancel(id as u32,f.generation,f.ticket),1);
                f.timer.take();
                assert_eq!(unsafe{if warm{pr_fixed32_warm_resume(id as i32,1)}else{pr_fixed32_resume(id as i32,1)}},0);
                f.complete(id,true,warm);abandoned+=1;
            }
        }
        let mut quantum=0usize;
        while !closed{
            // Prefer lowest already-hot world. New worlds are opened only
            // while previous worlds have suspended; still bound admission
            // so a continuous stream of synchronous jobs cannot starve I/O.
            if adaptive&&quantum>=capacity&&slots.iter().any(Option::is_some){break}
            let start=if adaptive{0}else{next};
            let Some(id)=(0..capacity).map(|i|(i+start)%capacity).find(|&i|slots[i].is_none()) else{break};
            let active=slots.iter().any(Option::is_some);
            let job=if active{match rx.try_recv(){Ok(j)=>Some(j),Err(crossbeam_channel::TryRecvError::Empty)=>None,Err(crossbeam_channel::TryRecvError::Disconnected)=>{closed=true;None}}}
            else{match rx.recv(){Ok(j)=>Some(j),Err(_)=>{closed=true;None}}};
            let Some(job)=job else{break};
            if job.reply.as_ref().is_none_or(|r|r.is_closed()){continue}
            let boot_generation=if let Some(p)=persistent.as_ref(){
                match p.generation(){
                    Ok(g) if !accelerator||g==1=>g,
                    Ok(_)=>{
                        if let Some(tx)=job.reply{let _=tx.send(plain(StatusCode::SERVICE_UNAVAILABLE,"Immutable accelerator generation changed; restart required"));}
                        continue
                    },
                    Err(_)=>{
                        if let Some(tx)=job.reply{let _=tx.send(plain(StatusCode::SERVICE_UNAVAILABLE,"Persistent generation unavailable"));}
                        continue
                    }
                }
            }else{0};
            if warm&&!adaptive{next=(id+1)%capacity;}
            quantum+=1;
            let mut f=Frame::new(job);admitted+=1;
            let wait=unsafe{if let Some(p)=persistent.as_ref(){
                pr_fixed32_warm_begin(id as i32,&f.request,&mut f.response,p.bootstrap.as_ptr(),boot_generation)
            }else{pr_fixed32_begin(id as i32,&f.request,&mut f.response)}};
            if wait==0{f.complete(id,false,warm);completed+=1}
            else{f.arm(id,&mut generations,wait);slots[id]=Some(f);peak=peak.max(slots.iter().filter(|x|x.is_some()).count());}
        }
        if slots.iter().all(Option::is_none){if closed{break}continue}
        let(mut id,mut generation,mut ticket,mut status)=(0,0,0,-1);
        match unsafe{broker::isekai_ready_take(2,&mut id,&mut generation,&mut ticket,&mut status)}{
            0=>{},1=>{
                let id=id as usize;assert!(id<capacity);
                let mut f=slots[id].take().expect("completion without live slot");
                assert_eq!((generation,ticket),(f.generation,f.ticket));
                let fd=f.timer.take().unwrap();
                assert_eq!(status,1,"unexpected readiness failure");
                let mut ticks=0u64;
                assert_eq!(unsafe{libc::read(fd.as_raw_fd(),(&mut ticks as *mut u64).cast(),8)},8);
                assert_eq!(ticks,1);drop(fd);
                let cancel=f.closed();
                let wait=unsafe{if warm{pr_fixed32_warm_resume(id as i32,i32::from(cancel))}else{pr_fixed32_resume(id as i32,i32::from(cancel))}};
                if wait==0{f.complete(id,cancel,warm);if cancel{abandoned+=1}else{completed+=1}}
                else{assert!(!cancel);f.arm(id,&mut generations,wait);slots[id]=Some(f);}
            },_=>panic!("invalid broker result")
        }
    }
    assert_eq!(broker::isekai_ready_pending(),0);assert_eq!(broker::isekai_ready_shutdown(),1);
    unsafe{if warm{pr_fixed32_warm_shutdown()}else{pr_fixed32_root_shutdown()}};
    assert_eq!(admitted,completed+abandoned);
    if warm{println!("ISEKAI_WARM_FIXED32_DRAINED admitted={admitted} completed={completed} abandoned={abandoned} peak={peak} owner={owner}");}
    else{println!("SAKER_FIXED32_MAIN_DRAINED admitted={admitted} completed={completed} abandoned={abandoned} peak={peak} owner={owner}");}
}
