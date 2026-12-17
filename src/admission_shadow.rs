//! Opt-in observer in the real standalone satellite. It publishes structural
//! candidates for diagnostics, never routing modes or neutral snapshots.
use crate::admission_watch::{Candidate, Disposition, Entrypoint, Observer, Publication};
use std::{
    fs::{self, File},
    io::{self, Read, Seek, Write},
    os::{fd::FromRawFd, unix::fs::{MetadataExt, PermissionsExt}},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::{Arc, atomic::{AtomicBool, Ordering}},
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};
const PHP_SOURCE:&str=include_str!("../adapters/runtime/tools/EntrypointInspector.php");
const POLL:Duration=Duration::from_millis(250);
const PHP_TIME:Duration=Duration::from_millis(750);
const PASS_TIME:Duration=Duration::from_secs(2);

fn run(php:&Path,bytes:&[u8],stop:&AtomicBool,deadline:Instant)->io::Result<Candidate>{
    if stop.load(Ordering::Relaxed)||Instant::now()>=deadline{return Err(io::ErrorKind::Interrupted.into())}
    let fd=unsafe{libc::memfd_create(c"tensekai-source".as_ptr(),libc::MFD_CLOEXEC)};
    if fd<0{return Err(io::Error::last_os_error())}
    let mut input=unsafe{File::from_raw_fd(fd)};
    input.write_all(bytes)?;
    input.rewind()?;
    // Constant, embedded program; the observed PHP is stdin data only.
    let mut code=PHP_SOURCE.strip_prefix("<?php").ok_or_else(||io::Error::other("missing inspector prefix"))?.to_owned();
    code.push_str(r#"
$source = stream_get_contents(\STDIN, EntrypointInspector::MAX_BYTES + 1);
echo \is_string($source) ? EntrypointInspector::inspect($source) : 'classic';
"#);
    let mut child=Command::new(php).env_clear().current_dir("/")
        .args(["-n","-d","memory_limit=32M","-r",&code])
        .stdin(Stdio::from(input)).stdout(Stdio::piped()).stderr(Stdio::null()).spawn()?;
    let expires=deadline.min(Instant::now()+PHP_TIME);
    loop{
        match child.try_wait(){
            Ok(Some(s))=>{
                if !s.success(){return Err(io::Error::other("inspector failed"))}
                let mut bytes=Vec::new();
                child.stdout.take().ok_or_else(||io::Error::other("missing inspector output"))?
                    .take(32).read_to_end(&mut bytes)?;
                return match bytes.as_slice(){
                    b"combined-candidate"=>Ok(Candidate::Combined),
                    b"split-candidate"=>Ok(Candidate::Split),
                    b"classic"=>Ok(Candidate::Classic),
                    _=>Err(io::Error::other("invalid inspector output")),
                }
            }
            Ok(None) if Instant::now()<expires&&!stop.load(Ordering::Relaxed)=>thread::sleep(Duration::from_millis(5)),
            _=>{let _=child.kill();let _=child.wait();return Err(io::ErrorKind::TimedOut.into())}
        }
    }
}

pub(crate) struct Shadow{stop:Arc<AtomicBool>,worker:Option<JoinHandle<()>>,
    #[cfg(feature="experimental-ci-snapshot-bridge")]
    pub(crate) publication:Publication,
}
impl Shadow{
    pub(crate) fn start(php:PathBuf,root:&Path,routes:Vec<Entrypoint>)->io::Result<Self>{
        // Operator-supplied tool path, never from a tenant file. The shadow
        // experimental path is standalone and unprivileged only.
        let uid=unsafe{libc::geteuid()};
        if uid==0||!php.is_absolute()||fs::canonicalize(&php)?!=php||php.starts_with(root){
            return Err(io::Error::other("use an unprivileged standalone satellite and trusted canonical PHP CLI outside the deploy root"))
        }
        let m=fs::metadata(&php)?;
        if !m.is_file()||!matches!(m.uid(),0)&&m.uid()!=uid||m.permissions().mode()&0o022!=0{
            return Err(io::Error::other("unsafe inspector PHP CLI"))
        }
        let publication=Publication::default();
        let mut observer=Observer::new(File::open(root)?,routes,publication.clone())?;
        let stop=Arc::new(AtomicBool::new(false));let signal=stop.clone();
        #[cfg(feature="experimental-ci-snapshot-bridge")]
        let bridge_publication=publication.clone();
        let worker=thread::Builder::new().name("tensekai-admission-observer".into()).spawn(move||{
            while !signal.load(Ordering::Acquire){
                let deadline=Instant::now()+PASS_TIME;
                let changed=observer.reconcile(|bytes|run(&php,bytes,&signal,deadline).unwrap_or(Candidate::Classic));
                if changed{
                    if let Some(snapshot)=publication.snapshot(){
                        let candidates=snapshot.candidates.values().filter(|v|**v!=Candidate::Classic).count();
                        let classic_no_split=snapshot.candidates.keys().filter(|script|
                            snapshot.disposition(script)==Disposition::ClassicNoSupportedSplit).count();
                        eprintln!("TENSEKAI_ADMISSION_SHADOW epoch={} candidates={} routes={} requested_isekai={} classic_no_supported_split={}",
                            snapshot.epoch,candidates,snapshot.candidates.len(),snapshot.requested_isekai,classic_no_split);
                    }
                }
                thread::park_timeout(POLL);
            }
        })?;
        Ok(Self{stop,worker:Some(worker),
            #[cfg(feature="experimental-ci-snapshot-bridge")]
            publication:bridge_publication,
        })
    }
}
impl Drop for Shadow{
    fn drop(&mut self){
        self.stop.store(true,Ordering::Release);
        if let Some(t)=self.worker.take(){t.thread().unpark();let _=t.join();}
    }
}
