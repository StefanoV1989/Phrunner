//! QUIC transport foundation. No listener is created unless a future
//! HTTP/3 ingress adapter explicitly constructs this endpoint.
use serde::Deserialize;
use std::{io,net::{SocketAddr,UdpSocket},sync::Arc,time::Duration};
fn connections()->usize{128}
fn streams()->u32{32}
fn idle()->u32{30}
fn headers()->u64{32*1024}
#[derive(Clone,Debug,Deserialize)]
#[serde(default,deny_unknown_fields)]
pub struct Limits{
    pub max_connections:usize,
    pub max_streams:u32,
    pub idle_seconds:u32,
    pub max_header_bytes:u64,
}
impl Default for Limits{
    fn default()->Self{Self{max_connections:connections(),max_streams:streams(),idle_seconds:idle(),max_header_bytes:headers()}}
}
impl Limits{
    pub fn validate(&self)->Result<(),&'static str>{
        if !(1..=4096).contains(&self.max_connections)||!(1..=128).contains(&self.max_streams)||
            !(5..=120).contains(&self.idle_seconds)||!(4096..=65536).contains(&self.max_header_bytes){
            return Err("invalid HTTP/3 transport limits")
        }
        Ok(())
    }
    pub fn h3(&self)->h3::server::Builder{
        let mut builder=h3::server::builder();
        // Disable optional experimental GREASE emissions in this initial
        // interoperability profile; still accept unknown peer settings/frames.
        builder.max_field_section_size(self.max_header_bytes).enable_extended_connect(false).enable_datagram(false).send_grease(false);
        builder
    }
}
fn invalid(e:impl std::fmt::Display)->io::Error{io::Error::new(io::ErrorKind::InvalidInput,e.to_string())}
pub fn server_config(tls:&rustls::ServerConfig,limits:&Limits)->io::Result<quinn::ServerConfig>{
    limits.validate().map_err(invalid)?;
    // Reuse the already-loaded certificate resolver (including the optional
    // expiry guard). QUIC gets its own TLS 1.3 config; no early data or
    // resumed authentication that could bypass the resolver.
    let mut tls=tls.clone();
    tls.alpn_protocols=vec![b"h3".to_vec()];
    tls.max_early_data_size=0;
    tls.send_tls13_tickets=0;
    tls.session_storage=Arc::new(rustls::server::NoServerSessionStorage{});
    let crypto=quinn::crypto::rustls::QuicServerConfig::try_from(tls).map_err(invalid)?;
    let mut config=quinn::ServerConfig::with_crypto(Arc::new(crypto));
    // Keep peer identity stable for site admission; migration is not offered.
    config.migration(false);
    let mut transport=quinn::TransportConfig::default();
    transport.max_concurrent_bidi_streams(limits.max_streams.into());
    // HTTP/3 requires control and QPACK streams even with no extended CONNECT.
    transport.max_concurrent_uni_streams(8u32.into());
    transport.max_idle_timeout(Some(Duration::from_secs(limits.idle_seconds.into()).try_into().map_err(invalid)?));
    transport.stream_receive_window((256u32*1024).into());
    transport.receive_window((2u32*1024*1024).into());
    transport.send_window(2*1024*1024);
    transport.datagram_receive_buffer_size(None);
    config.transport_config(Arc::new(transport));
    Ok(config)
}
pub fn endpoint(socket:UdpSocket,config:quinn::ServerConfig)->io::Result<quinn::Endpoint>{
    socket.set_nonblocking(true)?;
    quinn::Endpoint::new(quinn::EndpointConfig::default(),Some(config),socket,Arc::new(quinn::TokioRuntime))
}
// A standalone endpoint must remain loopback-only under the existing
// security model. Public sockets will be opened by the trusted supervisor.
pub fn bind_loopback(address:SocketAddr)->io::Result<UdpSocket>{
    if !address.ip().is_loopback()||address.port()==0{return Err(invalid("QUIC standalone requires a nonzero loopback endpoint"))}
    UdpSocket::bind(address)
}
// Stateless address validation before allocating application connection state.
pub fn validate_peer(incoming:quinn::Incoming)->Option<quinn::Incoming>{
    if incoming.remote_address_validated(){Some(incoming)}
    else{let _=incoming.retry();None}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn bounds_and_defaults(){
        let limits:Limits=toml::from_str("").unwrap();assert!(limits.validate().is_ok());
        assert_eq!(limits.max_connections,128);assert_eq!(limits.max_streams,32);
        for value in ["max_connections=0","max_connections=4097","max_streams=129","idle_seconds=4","max_header_bytes=65537"]{
            assert!(toml::from_str::<Limits>(value).unwrap().validate().is_err());
        }
        assert!(toml::from_str::<Limits>("unexpected=true").is_err());
    }
    #[test]fn standalone_bind_is_confined(){
        for value in ["0.0.0.0:443","127.0.0.1:0","[::]:443"]{
            assert!(bind_loopback(value.parse().unwrap()).is_err());
        }
    }
}
