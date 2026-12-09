//! Shared protected HTTP-01 file validation; no PHP or network dependency.
use std::{fs::{self,OpenOptions},io::{self,Read},os::unix::fs::{MetadataExt,OpenOptionsExt},path::{Path,PathBuf}};
pub(crate) const PREFIX:&str="/.well-known/acme-challenge/";
const MAX_TOKEN:usize=256;
const MAX_BODY:usize=512;
fn bad(msg:&'static str)->io::Error{io::Error::new(io::ErrorKind::InvalidData,msg)}
pub(crate) fn protected(path:&Path,dir:bool)->io::Result<()>{
    if !path.is_absolute()||fs::canonicalize(path)?!=path{return Err(bad("ACME path must be canonical absolute"))}
    for (i,p) in path.ancestors().enumerate(){
        let m=fs::symlink_metadata(p)?;
        if m.uid()!=0||m.mode()&0o022!=0||m.file_type().is_symlink()||
            (if i==0&&!dir{!m.is_file()}else{!m.is_dir()}){
            return Err(bad("ACME paths must be protected by administrator ownership"))
        }
    }
    Ok(())
}
pub(crate) fn challenge_dir(webroot:&Path)->io::Result<PathBuf>{
    protected(webroot,true)?;
    let dir=webroot.join(".well-known/acme-challenge");
    protected(&dir,true)?;
    Ok(dir)
}
pub(crate) fn token(s:&str)->bool{
    (22..=MAX_TOKEN).contains(&s.len())&&s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'-'|b'_'))
}
pub(crate) fn read_token(dir:&Path,t:&str)->io::Result<Vec<u8>>{
    if !token(t){return Err(bad("invalid token"))}
    // Every ancestor was verified during startup. Only trusted root can
    // change the directories; recheck before opening to reject symlinks.
    protected(dir,true)?;
    let file=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK).open(dir.join(t))?;
    let m=file.metadata()?;
    if !m.is_file()||m.uid()!=0||m.mode()&0o022!=0||m.nlink()!=1||m.len()>MAX_BODY as u64{return Err(bad("invalid challenge file"))}
    let mut data=Vec::new();file.take((MAX_BODY+1) as u64).read_to_end(&mut data)?;
    let text=std::str::from_utf8(&data).map_err(|_|bad("invalid key authorization"))?;
    let (prefix,thumbprint)=text.split_once('.').ok_or_else(||bad("invalid key authorization"))?;
    if data.len()>MAX_BODY||prefix!=t||thumbprint.len()!=43||!token(thumbprint){return Err(bad("invalid key authorization"))}
    Ok(data)
}
