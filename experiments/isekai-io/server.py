import asyncio
async def handle(reader,writer):
    try:
        line=await asyncio.wait_for(reader.readline(),3)
        if line:
            await asyncio.sleep(.005);writer.write(line);await writer.drain()
    except (ConnectionError,asyncio.TimeoutError):pass
    finally:
        writer.close()
        try:await writer.wait_closed()
        except ConnectionError:pass
async def main():
    server=await asyncio.start_server(handle,'127.0.0.1',0,backlog=256)
    print(server.sockets[0].getsockname()[1],flush=True)
    async with server:await server.serve_forever()
asyncio.run(main())
