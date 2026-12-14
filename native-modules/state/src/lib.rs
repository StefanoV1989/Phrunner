//! Experimental native module activation metadata. No execution, compiler, IPC,
//! observer, privilege boundary or web integration. Caller must supply a trusted
//! private storage directory and serialize authorized activation operations.
use std::{fs::{self, File, OpenOptions}, io::{self, Read, Write}, path::Path,
    sync::atomic::{AtomicU64, Ordering}};
static TEMP_SEQUENCE: AtomicU64 = AtomicU64::new(0);
const MAX_RECORD: u64 = 512;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Active {
    pub generation: u64,
    pub source_digest: String,
    pub artifact_digest: String,
}
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct State {
    pub enabled: bool,
    pub active: Option<Active>,
}
#[derive(Debug, PartialEq, Eq)]
pub enum SourceStatus { NotBuilt, Current, NeedsBuild, Missing }
#[derive(Debug, PartialEq, Eq)]
pub enum Restart<'a> { Disabled, NotBuilt, Verified(&'a Active), InvalidArtifact }
fn invalid() -> io::Error { io::Error::new(io::ErrorKind::InvalidData, "invalid native activation metadata") }
/// Single path segment only. Site scope is separately enforced by the future
/// trusted control plane; case-sensitive module names are preserved.
pub fn valid_module_name(s: &str) -> bool {
    !s.is_empty() && s.len() <= 64 && s.as_bytes()[0].is_ascii_alphanumeric()
        && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}
fn digest(s: &str) -> bool { s.len()==64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) }
impl State {
    pub fn source_status(&self, observed: Option<&str>) -> SourceStatus {
        match (self.active.as_ref(), observed) {
            (_, None) => SourceStatus::Missing,
            (None, Some(_)) => SourceStatus::NotBuilt,
            (Some(a), Some(d)) if a.source_digest == d => SourceStatus::Current,
            (Some(_), Some(_)) => SourceStatus::NeedsBuild,
        }
    }
    /// Source state deliberately does not enter this decision. A caller must
    /// independently verify the immutable artifact digest and authorization.
    pub fn restart<'a>(&'a self, verified_artifact_digest: Option<&str>) -> Restart<'a> {
        if !self.enabled { return Restart::Disabled; }
        match self.active.as_ref() {
            None => Restart::NotBuilt,
            Some(a) if verified_artifact_digest == Some(a.artifact_digest.as_str()) => Restart::Verified(a),
            Some(_) => Restart::InvalidArtifact,
        }
    }
    fn validate(&self) -> io::Result<()> {
        if let Some(a) = &self.active {
            if a.generation == 0 || !digest(&a.source_digest) || !digest(&a.artifact_digest) { return Err(invalid()); }
        }
        Ok(())
    }
    fn encode(&self) -> io::Result<String> {
        self.validate()?;
        let mut out = format!("saker-native-state-v1\n{}\n", u8::from(self.enabled));
        match &self.active {
            None => out.push_str("none\n"),
            Some(a) => out.push_str(&format!("{}\n{}\n{}\n",a.generation,a.source_digest,a.artifact_digest)),
        }
        Ok(out)
    }
    fn decode(text: &str) -> io::Result<Self> {
        let mut lines = text.lines();
        if lines.next() != Some("saker-native-state-v1") { return Err(invalid()); }
        let enabled = match lines.next() { Some("0") => false, Some("1") => true, _ => return Err(invalid()) };
        let active = match lines.next() {
            Some("none") => None,
            Some(g) => Some(Active {
                generation: g.parse().map_err(|_| invalid())?,
                source_digest: lines.next().ok_or_else(invalid)?.into(),
                artifact_digest: lines.next().ok_or_else(invalid)?.into(),
            }),
            None => return Err(invalid()),
        };
        if lines.next().is_some() { return Err(invalid()); }
        let state = Self { enabled, active };
        state.validate()?;
        Ok(state)
    }
}
/// The directory must already be created and owned by the trusted control plane,
/// not writable by tenant PHP/build workers. Missing metadata is disabled.
/// Corrupt/oversized metadata is an error, never a source-build trigger.
pub fn load(private_dir: &Path) -> io::Result<State> {
    let file = match File::open(private_dir.join("active.state")) {
        Ok(f) => f,
        Err(e) if e.kind()==io::ErrorKind::NotFound => return Ok(State::default()),
        Err(e) => return Err(e),
    };
    let mut data=String::new();
    file.take(MAX_RECORD+1).read_to_string(&mut data)?;
    if data.len() as u64 > MAX_RECORD { return Err(invalid()); }
    State::decode(&data)
}
/// Publish metadata only after artifact verification, health validation, and
/// durable artifact staging by the future deployment coordinator. An error
/// after rename (directory sync failure) has uncertain durability and requires
/// reconciliation; never silently claim the previous generation remains active.
/// Callers must not publish stale or concurrently prepared generations.
pub fn persist(private_dir: &Path, state: &State) -> io::Result<()> {
    let data=state.encode()?;
    let serial=TEMP_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    let tmp=private_dir.join(format!(".active-{}-{}.tmp",std::process::id(),serial));
    let mut opts=OpenOptions::new();
    opts.write(true).create_new(true);
    #[cfg(unix)] { use std::os::unix::fs::OpenOptionsExt; opts.mode(0o600); }
    let mut file=opts.open(&tmp)?;
    let result=(|| {
        file.write_all(data.as_bytes())?;
        file.sync_all()?;
        drop(file);
        fs::rename(&tmp, private_dir.join("active.state"))?;
        File::open(private_dir)?.sync_all()?;
        Ok(())
    })();
    if result.is_err() { let _=fs::remove_file(tmp); }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Temp(std::path::PathBuf);
    impl Temp {
        fn new() -> Self {
            let id=TEMP_SEQUENCE.fetch_add(1,Ordering::Relaxed);
            let p=std::env::temp_dir().join(format!("saker-native-state-{}-{}",std::process::id(),id));
            fs::create_dir(&p).unwrap(); Self(p)
        }
    }
    impl Drop for Temp { fn drop(&mut self) { let _=fs::remove_dir_all(&self.0); } }
    fn state(g:u64, source:char, artifact:char) -> State {
        State { enabled:true, active:Some(Active {
            generation:g, source_digest:source.to_string().repeat(64), artifact_digest:artifact.to_string().repeat(64)
        }) }
    }
    #[test] fn module_names_are_not_paths() {
        for ok in ["OCR","invoice_import","Module-1"] { assert!(valid_module_name(ok)); }
        for bad in ["","../OCR","native/OCR","/OCR","a\\b",".","a.b","a b","%2f","a\n","a;id","日本語"] {
            assert!(!valid_module_name(bad));
        }
    }
    #[test] fn unbuilt_is_disabled() {
        let t=Temp::new(); let s=load(&t.0).unwrap();
        assert_eq!(s.restart(None),Restart::Disabled);
        assert_eq!(s.source_status(Some(&"a".repeat(64))),SourceStatus::NotBuilt);
    }
    #[test] fn restart_while_dirty_uses_old_generation() {
        let t=Temp::new(); let old=state(1,'a','b');
        persist(&t.0,&old).unwrap();
        let loaded=load(&t.0).unwrap();
        assert_eq!(loaded.source_status(Some(&"c".repeat(64))),SourceStatus::NeedsBuild);
        assert_eq!(loaded.restart(Some(&"b".repeat(64))),Restart::Verified(old.active.as_ref().unwrap()));
        assert_eq!(loaded.source_status(None),SourceStatus::Missing);
        assert_eq!(loaded.restart(Some(&"b".repeat(64))),Restart::Verified(old.active.as_ref().unwrap()));
        assert_eq!(loaded.restart(Some(&"d".repeat(64))),Restart::InvalidArtifact);
        assert_eq!(loaded.restart(None),Restart::InvalidArtifact);
    }
    #[test] fn failed_candidate_does_not_replace_approved_record() {
        let t=Temp::new(); let old=state(1,'a','b'); persist(&t.0,&old).unwrap();
        let mut bad=state(2,'c','d'); bad.active.as_mut().unwrap().artifact_digest="bad".into();
        assert!(persist(&t.0,&bad).is_err());
        assert_eq!(load(&t.0).unwrap(),old);
    }
    #[test] fn explicit_publish_and_disable_survive_restart() {
        let t=Temp::new(); persist(&t.0,&state(1,'a','b')).unwrap();
        let mut next=state(2,'c','d'); persist(&t.0,&next).unwrap();
        assert_eq!(load(&t.0).unwrap(),next);
        next.enabled=false; persist(&t.0,&next).unwrap();
        assert_eq!(load(&t.0).unwrap().restart(Some(&"d".repeat(64))),Restart::Disabled);
    }
    #[test] fn corrupt_metadata_fails_closed() {
        let t=Temp::new();
        fs::write(t.0.join("active.state"),"garbage").unwrap();
        assert!(load(&t.0).is_err());
        fs::write(t.0.join("active.state"),"a".repeat(513)).unwrap();
        assert!(load(&t.0).is_err());
    }
}
