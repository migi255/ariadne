"""Loopback TCP to Unix-socket relay, run inside TogoMCP's network namespace (evaluation tooling).

TogoMCP's endpoint registry points at 127.0.0.1:PORT; the namespace has no other network, so the only
reachable service is the gateway behind SOCKET.

    relay.py PORT SOCKET
"""

import asyncio
import os
import sys


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    finally:
        writer.close()


async def main(port, path):
    async def connect(reader, writer):
        try:
            upstream_reader, upstream_writer = await asyncio.open_unix_connection(path)
        except OSError:
            writer.close()
            return
        await asyncio.gather(pipe(reader, upstream_writer), pipe(upstream_reader, writer), return_exceptions=True)
    server = await asyncio.start_server(connect, "127.0.0.1", port)
    parent = os.getppid()
    async with server:
        while os.getppid() == parent:  # Exit with the launcher, never outlive TogoMCP.
            await asyncio.sleep(0.5)


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), sys.argv[2]))
