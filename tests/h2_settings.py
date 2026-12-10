"""Minimal wire-level SETTINGS probe; no third-party HTTP/2 dependency."""
import socket,ssl,struct
def advertised_limit(address,port,host,ca=None):
    ctx=ssl.create_default_context(cafile=ca) if ca else ssl._create_unverified_context()
    ctx.set_alpn_protocols(['h2'])
    with socket.create_connection((address,port),timeout=5) as raw:
        with ctx.wrap_socket(raw,server_hostname=host) as conn:
            assert conn.selected_alpn_protocol()=='h2'
            conn.sendall(b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'+b'\x00\x00\x00\x04\x00\x00\x00\x00\x00')
            def exact(n):
                data=b''
                while len(data)<n:
                    chunk=conn.recv(n-len(data))
                    if not chunk:raise EOFError('HTTP/2 frame')
                    data+=chunk
                return data
            for _ in range(32):
                h=exact(9);size=int.from_bytes(h[:3],'big')
                assert size<=65536
                payload=exact(size)
                if h[3]==4 and h[4]==0:
                    assert size%6==0
                    settings=dict(struct.iter_unpack('!HI',payload))
                    conn.sendall(b'\x00\x00\x00\x04\x01\x00\x00\x00\x00')
                    return settings.get(3)
            raise AssertionError('no server SETTINGS')
