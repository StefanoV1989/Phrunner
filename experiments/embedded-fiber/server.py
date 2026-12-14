import asyncio
async def handle(reader,writer):
    try:
        payload=await asyncio.wait_for(reader.readline(),3)
        if len(payload)>1024 or not payload.endswith(b'\n'):raise ValueError('invalid payload')
        delay=int(payload.rstrip().split()[-1])
        if delay not in (0,5,20):raise ValueError('invalid delay')
        if delay:await asyncio.sleep(delay/1000)
        writer.write(payload);await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()
async def main():
    server=await asyncio.start_server(handle,'127.0.0.1',0,backlog=256)
    print(server.sockets[0].getsockname()[1],flush=True)
    async with server:await server.serve_forever()
asyncio.run(main())
