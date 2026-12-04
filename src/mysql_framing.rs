//! Shared bounded MySQL 4.1 command/result framing; no SQL or row reconstruction.
use super::*;
fn validate_error(b:&[u8])->Result<()>{
    if b.len()<9||b[0]!=0xff||b[3]!=b'#'||!b[4..9].iter().all(|c|c.is_ascii_uppercase()||c.is_ascii_digit()){return Err(invalid())}
    Ok(())
}
fn validate_column(mut b:&[u8])->Result<()>{
    // ColumnDefinition41: six length-encoded strings, 0x0c fixed block.
    for _ in 0..6{
        let n=usize::try_from(lenenc(&mut b)?).map_err(|_|invalid())?;
        take(&mut b,n)?;
    }
    if lenenc(&mut b)?!=12||b.len()!=12{return Err(invalid())}
    Ok(())
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub(super) enum Phase{
    Idle, First(u8), PrepareParams{left:u64,cols:u64}, PrepareParamEnd(u64),
    PrepareCols(u64), PrepareColEnd, Columns{left:u64,cmd:u8},
    ColumnEnd(u8), Rows(u8), Quit,
}
fn prepare_cols(cols:u64)->Phase{if cols==0{Phase::Idle}else{Phase::PrepareCols(cols)}}
fn after_status(cmd:u8,status:u16)->Result<Phase>{
    if status&MORE==0{Ok(Phase::Idle)}else if cmd==3{Ok(Phase::First(cmd))}else{Err(invalid())}
}
pub(super) fn command_phase(b:&[u8])->Result<Phase>{
    let cmd=*b.first().ok_or_else(invalid)?;
    match cmd{
        1 if b.len()==1=>Ok(Phase::Quit),
        0x19 if b.len()==5=>Ok(Phase::Idle),
        0x18 if b.len()>=7=>Ok(Phase::Idle),
        0x0e|0x1f if b.len()==1=>Ok(Phase::First(cmd)),
        0x1a if b.len()==5=>Ok(Phase::First(cmd)),
        2|3|0x16 if b.len()>1=>Ok(Phase::First(cmd)),
        0x17 if b.len()>=10&&b[5]==0=>Ok(Phase::First(cmd)),
        0x1b if b==[0x1b,1,0]=>Ok(Phase::First(cmd)),
        _=>Err(invalid())
    }
}
pub(super) fn next_phase(phase:Phase,b:&[u8])->Result<Phase>{
    let tag=*b.first().ok_or_else(invalid)?;
    match phase{
        Phase::First(0x16)=>{
            if tag==0xff{validate_error(b)?;return Ok(Phase::Idle)}
            if b.len()!=12||tag!=0||b[9]!=0{return Err(invalid())}
            let cols=u16le(&b[5..])? as u64;let params=u16le(&b[7..])? as u64;
            if cols>MAX_COLUMNS||params>MAX_COLUMNS{return Err(invalid())}
            Ok(if params>0{Phase::PrepareParams{left:params,cols}}else{prepare_cols(cols)})
        },
        Phase::First(cmd)=>{
            match tag{
                0xfb=>Err(invalid()), // Never expose a LOCAL INFILE request.
                0xff=>{validate_error(b)?;Ok(Phase::Idle)},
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
            validate_column(b)?;
            Ok(if left==1{Phase::PrepareParamEnd(cols)}else{Phase::PrepareParams{left:left-1,cols}})
        },
        Phase::PrepareParamEnd(cols)=>{eof_status(b)?;Ok(prepare_cols(cols))},
        Phase::PrepareCols(left)=>{
            validate_column(b)?;
            Ok(if left==1{Phase::PrepareColEnd}else{Phase::PrepareCols(left-1)})
        },
        Phase::PrepareColEnd=>{eof_status(b)?;Ok(Phase::Idle)},
        Phase::Columns{left,cmd}=>{
            validate_column(b)?;
            Ok(if left==1{Phase::ColumnEnd(cmd)}else{Phase::Columns{left:left-1,cmd}})
        },
        Phase::ColumnEnd(cmd)=>{eof_status(b)?;Ok(Phase::Rows(cmd))},
        Phase::Rows(cmd)=>{
            if tag==0xff{validate_error(b)?;Ok(Phase::Idle)}
            else if tag==0xfe&&b.len()<9{after_status(cmd,eof_status(b)?)}
            else{Ok(Phase::Rows(cmd))}
        },
        _=>Err(invalid())
    }
}
pub(super) fn frame_len(h:&[u8])->Result<usize>{
    if h.len()<4{return Err(invalid())}
    let n=h[0]as usize|((h[1]as usize)<<8)|((h[2]as usize)<<16);
    if n==0||n>MAX_PACKET{return Err(invalid())}Ok(n+4)
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn malformed_commands_and_results(){
        for b in [&[0x19][..],&[0x18,0],&[0x0e,0],&[0x1f,0],&[0x1a],&[3],&[0x16]]{
            assert!(command_phase(b).is_err());
        }
        assert!(next_phase(Phase::First(3),&[0xff]).is_err());
        assert!(next_phase(Phase::First(3),&[0,0,0,2,0]).is_err());
        assert!(next_phase(Phase::Columns{left:1,cmd:3},&[0,0,0,0,0,0,12]).is_err());
        assert!(next_phase(Phase::First(3),&[0xfc,1,0,0]).is_err());
        assert_eq!(next_phase(Phase::First(3),error_packet()).unwrap(),Phase::Idle);
    }
}
