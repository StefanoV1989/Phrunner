//! Internal datagram framing for future master/satellite QUIC relay.
//! Socket ownership must bind the sender to a generation; this codec alone
//! does not authorize the peer address or permit arbitrary UDP forwarding.
use std::net::{IpAddr,Ipv4Addr,Ipv6Addr,SocketAddr};
pub const MAX_PAYLOAD:usize=65507;
const HEADER:usize=24;
const MAGIC:[u8;4]=*b"SQD1";
fn peer_ok(peer:SocketAddr)->bool{
    peer.port()!=0&&!peer.ip().is_unspecified()&&!peer.ip().is_multicast()&&
    !matches!(peer.ip(),IpAddr::V4(a) if a.is_broadcast())
}
pub fn encode(peer:SocketAddr,payload:&[u8],out:&mut Vec<u8>)->Option<()>{
    if !peer_ok(peer)||payload.is_empty()||payload.len()>MAX_PAYLOAD{return None}
    // Initial deployment deliberately excludes scoped IPv6 addresses until
    // the public listener and pktinfo transport carry scope explicitly.
    if matches!(peer,SocketAddr::V6(a) if a.scope_id()!=0||a.flowinfo()!=0){return None}
    out.clear();out.extend_from_slice(&MAGIC);
    match peer.ip(){
        IpAddr::V4(a)=>{out.push(4);out.extend_from_slice(&a.octets());out.extend_from_slice(&[0;12]);}
        IpAddr::V6(a)=>{out.push(6);out.extend_from_slice(&a.octets());}
    }
    out.extend_from_slice(&peer.port().to_be_bytes());out.push(0);
    out.extend_from_slice(payload);Some(())
}
pub fn decode(data:&[u8])->Option<(SocketAddr,&[u8])>{
    if !(HEADER+1..=HEADER+MAX_PAYLOAD).contains(&data.len())||data[..4]!=MAGIC||data[23]!=0{return None}
    let ip=match data[4]{
        4 if data[9..21]==[0;12]=>IpAddr::V4(Ipv4Addr::new(data[5],data[6],data[7],data[8])),
        6=>IpAddr::V6(Ipv6Addr::from(<[u8;16]>::try_from(&data[5..21]).ok()?)),
        _=>return None
    };
    let peer=SocketAddr::new(ip,u16::from_be_bytes([data[21],data[22]]));
    peer_ok(peer).then_some((peer,&data[HEADER..]))
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn roundtrip_and_reject(){
        let mut frame=Vec::new();
        for address in ["192.0.2.1:44321","[2001:db8::1]:44321"]{
            let peer:SocketAddr=address.parse().unwrap();
            encode(peer,b"packet",&mut frame).unwrap();
            assert_eq!(decode(&frame),Some((peer,&b"packet"[..])));
            assert!(decode(&frame[..HEADER]).is_none());
            let mut bad=frame.clone();bad[23]=1;assert!(decode(&bad).is_none());
        }
        for address in ["0.0.0.0:1","224.0.0.1:1","255.255.255.255:1","127.0.0.1:0","[ff02::1]:1"]{
            assert!(encode(address.parse().unwrap(),b"x",&mut frame).is_none());
        }
        assert!(encode("127.0.0.1:1".parse().unwrap(),&[],&mut frame).is_none());
        assert!(encode("127.0.0.1:1".parse().unwrap(),&vec![0;MAX_PAYLOAD+1],&mut frame).is_none());
    }
}
