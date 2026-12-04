//! Experimental native physical lease. No session actor or duplex channel.
//! All command/result framing is validated on the owning PHP thread.
//! Tokio is used only for socket readiness/timeouts and asynchronous reset.
//! No raw socket or borrowed PHP data escapes into a task.
use super::*;
use tokio::io::AsyncBufReadExt;

#[derive(Clone,Copy,Debug,PartialEq,Eq)]
enum Phase{
    Idle, First(u8), PrepareParams{left:u64,cols:u64}, PrepareParamEnd(u64),
    PrepareCols(u64), PrepareColEnd, Columns{left:u64,cmd:u8},
    ColumnEnd(u8), Rows(u8), Quit,
}
fn prepare_cols(cols:u64)->Phase{if cols==0{Phase::Idle}else{Phase::PrepareCols(cols)}}
fn after_status(cmd:u8,status:u16)->Result<Phase>{
    if status&MORE==0{Ok(Phase::Idle)}else if cmd==3{Ok(Phase::First(cmd))}else{Err(invalid())}
}
fn command_phase(b:&[u8])->Result<Phase>{
    let cmd=*b.first().ok_or_else(invalid)?;
    match cmd{
        1 if b.len()==1=>Ok(Phase::Quit),
        0x19|0x18=>Ok(Phase::Idle),
        2|3|0x0e|0x16|0x1a|0x1f=>Ok(Phase::First(cmd)),
        0x17 if b.len()>=10&&b[5]==0=>Ok(Phase::First(cmd)),
        0x1b if b==[0x1b,1,0]=>Ok(Phase::First(cmd)),
        _=>Err(invalid())
    }
}
fn next_phase(phase:Phase,b:&[u8])->Result<Phase>{
    let tag=*b.first().ok_or_else(invalid)?;
    match phase{
        Phase::First(0x16)=>{
            if tag==0xff{return Ok(Phase::Idle)}
            if b.len()!=12||tag!=0{return Err(invalid())}
            let cols=u16le(&b[5..])? as u64;let params=u16le(&b[7..])? as u64;
            if cols>MAX_COLUMNS||params>MAX_COLUMNS{return Err(invalid())}
            Ok(if params>0{Phase::PrepareParams{left:params,cols}}else{prepare_cols(cols)})
        },
        Phase::First(cmd)=>{
            match tag{
                0xfb=>Err(invalid()), // Never expose a LOCAL INFILE request.
                0xff=>Ok(Phase::Idle),
                0=>after_status(cmd,ok_status(b)?),
                0xfe if b.len()==5=>after_status(cmd,eof_status(b)?),
                _=>{
                    if cmd!=3&&cmd!=0x17{return Err(invalid())}
                    let mut count=b;let n=lenenc(&mut count)?;
                    if n==0||n>MAX_COLUMNS||!count.is_empty(){return Err(invalid())}
                    Ok(Phase::Columns{left:n,cmd})
                }
            }
        },
        Phase::PrepareParams{left,cols}=>{
            if tag==0xff{return Err(invalid())}
            Ok(if left==1{Phase::PrepareParamEnd(cols)}else{Phase::PrepareParams{left:left-1,cols}})
        },
        Phase::PrepareParamEnd(cols)=>{eof_status(b)?;Ok(prepare_cols(cols))},
        Phase::PrepareCols(left)=>{
            if tag==0xff{return Err(invalid())}
            Ok(if left==1{Phase::PrepareColEnd}else{Phase::PrepareCols(left-1)})
        },
        Phase::PrepareColEnd=>{eof_status(b)?;Ok(Phase::Idle)},
        Phase::Columns{left,cmd}=>{
            if tag==0xff{return Err(invalid())}
            Ok(if left==1{Phase::ColumnEnd(cmd)}else{Phase::Columns{left:left-1,cmd}})
        },
        Phase::ColumnEnd(cmd)=>{eof_status(b)?;Ok(Phase::Rows(cmd))},
        Phase::Rows(cmd)=>{
            if tag==0xff{Ok(Phase::Idle)}
            else if tag==0xfe&&b.len()<9{after_status(cmd,eof_status(b)?)}
            else{Ok(Phase::Rows(cmd))}
        },
        _=>Err(invalid())
    }
}
fn frame_len(h:&[u8])->Result<usize>{
    if h.len()<4{return Err(invalid())}
    let n=h[0]as usize|((h[1]as usize)<<8)|((h[2]as usize)<<16);
    if n==0||n>MAX_PACKET{return Err(invalid())}Ok(n+4)
}
pub(super) struct Lease{
    back:Option<Backend>,
    pool:Arc<Pool>,
    slot:Option<OwnedSemaphorePermit>,
    admission:Option<OwnedSemaphorePermit>,
    phase:Phase,
    command:Vec<u8>,
    reply:Packet,
    offset:usize,
    seq:u8,
    deadline:Option<Instant>,
    started:Option<Instant>,
    cmd:u8,
    session_start:Option<Instant>,
    sampled:bool,
    poisoned:bool,
}
impl Lease{
    pub(super) fn new(back:Backend,pool:Arc<Pool>,slot:OwnedSemaphorePermit,admission:OwnedSemaphorePermit,sampled:bool)->Self{
        Self{back:Some(back),pool,slot:Some(slot),admission:Some(admission),phase:Phase::Idle,command:Vec::with_capacity(512),reply:Packet(Vec::with_capacity(2048)),offset:0,seq:1,deadline:None,started:None,cmd:0,session_start:sampled.then(Instant::now),sampled,poisoned:false}
    }
    fn remaining(&self)->Result<Duration>{
        self.deadline.and_then(|d|d.checked_duration_since(Instant::now())).filter(|d|!d.is_zero()).ok_or_else(timed_out)
    }
    fn finish_command(&mut self){
        if self.sampled{finish(self.pool.profile.commands.get(self.cmd as usize),self.started.take());}
        self.deadline=None;
    }
    fn send_frame(&mut self,rt:&tokio::runtime::Handle,frame:&[u8])->Result<bool>{
        if self.phase!=Phase::Idle||self.offset!=self.reply.0.len()||frame[3]!=0||frame_len(frame)?!=frame.len(){return Err(invalid())}
        let next=command_phase(&frame[4..])?;
        if next==Phase::Quit{self.phase=next;return Ok(false)} // COM_QUIT is logical only.
        self.cmd=frame[4];self.seq=1;
        self.deadline=Some(Instant::now()+Duration::from_secs(30));
        self.started=self.sampled.then(Instant::now);
        let remaining=self.remaining()?;
        let back=self.back.as_mut().ok_or_else(invalid)?;
        // No write may overtake an unread result. BufReader has no pending writes.
        if !back.io.buffer().is_empty(){return Err(invalid())}
        let n=match back.io.get_ref().try_write(frame){
            Ok(n)=>n,Err(e) if e.kind()==io::ErrorKind::WouldBlock=>0,Err(e)=>return Err(e)
        };
        if n<frame.len(){
            rt.block_on(async{timeout(remaining,back.write_all(&frame[n..])).await}).map_err(|_|timed_out())??;
        }
        self.phase=next;
        if next==Phase::Idle{self.finish_command()}
        Ok(n<frame.len())
    }
    pub(super) fn write(&mut self,rt:&tokio::runtime::Handle,mut bytes:&[u8])->Result<bool>{
        // Once poisoned, never allow subsequent I/O to make a failed stream reusable.
        if self.poisoned{return Err(invalid())}
        // A panic or any error keeps this lease poisoned until destruction.
        self.poisoned=true;
        let mut waited=false;
        while !bytes.is_empty(){
            if self.phase!=Phase::Idle||self.offset!=self.reply.0.len(){return Err(invalid())}
            // Common mysqlnd path: entire packet in the caller's buffer.
            if self.command.is_empty()&&bytes.len()>=4{
                let total=frame_len(bytes)?;
                if bytes[3]!=0{return Err(invalid())}
                if bytes.len()>=total{
                    waited|=self.send_frame(rt,&bytes[..total])?;
                    bytes=&bytes[total..];continue
                }
            }
            // Fragmented header/payload: never send unvalidated fragments.
            if self.command.len()<4{
                let n=(4-self.command.len()).min(bytes.len());
                self.command.extend_from_slice(&bytes[..n]);bytes=&bytes[n..];
                if self.command.len()<4{continue}
            }
            let total=frame_len(&self.command)?;
            if self.command[3]!=0{return Err(invalid())}
            let n=(total-self.command.len()).min(bytes.len());
            self.command.extend_from_slice(&bytes[..n]);bytes=&bytes[n..];
            if self.command.len()==total{
                let mut frame=std::mem::take(&mut self.command);
                waited|=self.send_frame(rt,&frame)?;
                frame.clear();
                self.command=if frame.capacity()>256*1024{Vec::with_capacity(512)}else{frame};
            }
        }
        self.poisoned=false;Ok(waited)
    }
    fn load_reply(&mut self,rt:&tokio::runtime::Handle)->Result<bool>{
        if self.phase==Phase::Idle||self.phase==Phase::Quit||!self.command.is_empty(){return Err(invalid())}
        let remaining=self.remaining()?;
        let back=self.back.as_mut().ok_or_else(invalid)?;
        let buffered=back.io.buffer();
        let ready=if buffered.len()>=4{
            let total=frame_len(buffered)?;
            if buffered[3]!=self.seq{return Err(invalid())}
            if buffered.len()>=total{
                self.reply.0.clear();self.reply.0.extend_from_slice(&buffered[..total]);
                back.io.consume(total);self.seq=self.seq.wrapping_add(1);true
            }else{false}
        }else{false};
        if !ready{
            rt.block_on(async{timeout(remaining,read_into(back,&mut self.seq,&mut self.reply)).await}).map_err(|_|timed_out())??;
        }
        self.phase=next_phase(self.phase,self.reply.body())?;
        self.offset=0;
        if self.phase==Phase::Idle{self.finish_command()}
        Ok(!ready)
    }
    pub(super) fn read(&mut self,rt:&tokio::runtime::Handle,out:&mut[u8])->(Result<usize>,usize){
        if self.poisoned{return (Err(invalid()),0)}
        self.poisoned=true;
        let mut waited=false;
        let result=(||{
            if self.offset==self.reply.0.len(){
                if self.reply.0.capacity()>256*1024{self.reply.0=Vec::with_capacity(2048);self.offset=0;}
                waited=self.load_reply(rt)?;
            }
            let n=out.len().min(self.reply.0.len()-self.offset);
            out[..n].copy_from_slice(&self.reply.0[self.offset..self.offset+n]);
            self.offset+=n;Ok(n)
        })();
        if result.is_ok(){self.poisoned=false}
        (result,usize::from(waited))
    }
    pub(super) fn close(mut self,rt:&tokio::runtime::Handle,failed:bool){
        if self.sampled{finish(Some(&self.pool.profile.phases[2]),self.session_start.take());}
        // Only a fully consumed, explicitly closed logical session can be reset
        // and reused. Do not attempt to recover an uncertain protocol stream.
        if failed||self.poisoned||self.phase!=Phase::Quit||!self.command.is_empty()||self.offset!=self.reply.0.len(){return}
        if self.back.as_ref().is_some_and(|b|!b.io.buffer().is_empty()){return}
        let Some(back)=self.back.take() else{return};
        let Some(slot)=self.slot.take() else{return};
        let Some(admission)=self.admission.take() else{return};
        let pool=self.pool.clone();let sampled=self.sampled;
        rt.spawn(async move{
            let _admission=admission;
            pool.recycle(back,if sampled{Some(&pool.profile)}else{None}).await;
            drop(slot);
        });
    }
}
impl Drop for Lease{
    fn drop(&mut self){
        if let Some(back)=self.back.take(){
            drop(back);self.pool.discarded.fetch_add(1,Ordering::Relaxed);
        }
        // Drop socket before permit, and admission last.
        drop(self.slot.take());drop(self.admission.take());
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn direct_response_states(){
        assert_eq!(command_phase(&[1]).unwrap(),Phase::Quit);
        assert!(command_phase(&[1,0]).is_err());
        assert!(command_phase(&[0x11]).is_err());
        assert!(command_phase(&[0x17,0,0,0,0,1,0,0,0,0]).is_err());
        assert!(next_phase(Phase::First(3),&[0xfb]).is_err());
        assert!(next_phase(Phase::First(3),&[252,1]).is_err());
        assert!(next_phase(Phase::First(3),&[252,1,16]).is_err());
        let eof=[0xfe,0,0,2,0];
        let mut phase=Phase::First(0x16);
        for p in [&[0,1,0,0,0,1,0,1,0,0,0,0][..],&[1,2],&eof,&[1,2],&eof]{
            phase=next_phase(phase,p).unwrap();
        }
        assert_eq!(phase,Phase::Idle);
        let mut phase=Phase::First(3);
        for p in [&[1][..],&[1,2],&eof,&[0xfb],&eof]{phase=next_phase(phase,p).unwrap();}
        assert_eq!(phase,Phase::Idle);
        let more=[0xfe,0,0,10,0];
        assert_eq!(next_phase(Phase::Rows(3),&more).unwrap(),Phase::First(3));
        assert!(next_phase(Phase::Rows(0x17),&more).is_err());
        assert!(next_phase(Phase::ColumnEnd(3),&[0,0,0,2,0,0,0]).is_err());
        assert!(frame_len(&[0,0,0,0]).is_err());
        assert!(frame_len(&[1,0,128,0]).is_err());
        assert_eq!(frame_len(&[1,0,0,0]).unwrap(),5);
    }
    // Use a real loopback socket and a scripted peer, not a real MySQL server.
    // The PHP-facing synchronous API runs outside the Tokio executor.
    fn fault_lease(rt:&tokio::runtime::Runtime, payload:Vec<u8>, stall:bool)->(Lease,Arc<Pool>,Arc<Semaphore>,tokio::task::JoinHandle<()>){
        let (socket,peer,addr)=rt.block_on(async{
            let listener=tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
            let addr=listener.local_addr().unwrap();
            let socket=TcpStream::connect(addr).await.unwrap();
            let (peer,_)=listener.accept().await.unwrap();
            (socket,peer,addr)
        });
        let pool=Arc::new(Pool::new(Arc::new(Settings{listen:addr,upstream:addr,user:b"test".to_vec(),db:b"test".to_vec(),
            password:b"test".to_vec(),upstream_password:b"test".to_vec(),max:1})));
        let admission=Arc::new(Semaphore::new(1));
        let slot=pool.slots.clone().try_acquire_owned().unwrap();
        let permit=admission.clone().try_acquire_owned().unwrap();
        let actor=rt.spawn(async move{
            let mut peer=peer;
            let mut cmd=[0;5];
            peer.read_exact(&mut cmd).await.unwrap();
            assert_eq!(cmd,[1,0,0,0,3]);
            if stall{tokio::time::sleep(Duration::from_millis(250)).await;}
            else if !payload.is_empty(){peer.write_all(&payload).await.unwrap();}
            // Dropping the peer simulates EOF, including mid-frame.
        });
        let back=Backend{io:BufReader::new(socket),meta:BackendMeta{thread_id:1,status:2,version:[0;128]}};
        (Lease::new(back,pool.clone(),slot,permit,false),pool,admission,actor)
    }

    #[test]fn physical_faults_discard_and_release_capacity(){
        let rt=tokio::runtime::Builder::new_multi_thread().worker_threads(1).enable_all().build().unwrap();
        for (payload,stall) in [
            (vec![],false), // EOF before header
            (vec![7,0],false), // truncated header
            (vec![7,0,0,1,0,0],false), // truncated payload
            (vec![7,0,0,2,0,0,0,2,0,0,0],false), // wrong sequence
            (vec![1,0,0,1,0xfb],false), // forbidden LOCAL INFILE
            (vec![],true), // actual timed read of a stalled peer
        ]{
            let (mut lease,pool,admission,actor)=fault_lease(&rt,payload,stall);
            // Fragmented command must not be sent until complete.
            lease.write(rt.handle(),&[1,0]).unwrap();
            lease.write(rt.handle(),&[0,0,3]).unwrap();
            if stall{lease.deadline=Some(Instant::now()+Duration::from_millis(40));}
            let mut out=[0xa5;16];
            let (result,_)=lease.read(rt.handle(),&mut out);
            assert!(result.is_err());
            if stall{assert_eq!(result.unwrap_err().kind(),io::ErrorKind::TimedOut);}
            assert_eq!(out,[0xa5;16],"invalid data exposed to mysqlnd");
            assert!(lease.write(rt.handle(),&[1,0,0,0,1]).is_err(),"poisoned lease accepted command");
            assert!(lease.read(rt.handle(),&mut out).0.is_err(),"poisoned lease accepted read");
            lease.close(rt.handle(),false);
            assert_eq!(pool.discarded.load(Ordering::Relaxed),1);
            assert_eq!(pool.reset.load(Ordering::Relaxed),0);
            assert!(pool.idle.lock().unwrap().is_empty());
            assert_eq!(pool.slots.available_permits(),1);
            assert_eq!(admission.available_permits(),1);
            rt.block_on(actor).unwrap();
        }
    }

}
