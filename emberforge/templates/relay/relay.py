"""TCP relay between the host and an app on a network with no internet access.

Usage: python relay.py LISTEN_HOST LISTEN_PORT TARGET_HOST TARGET_PORT

It forwards bytes to one fixed target and nothing else: it is not a proxy, so the app
cannot use it to reach any other address. Uses only the standard library, so it runs on
the same base image as the app. EmberForge owns this file; the model never writes it.
"""
import asyncio
import sys

LISTEN_HOST, LISTEN_PORT, TARGET_HOST, TARGET_PORT = (
    sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
CONNECT_TIMEOUT = 5
CHUNK = 64 * 1024


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


async def handle(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
    try:
        target_r, target_w = await asyncio.wait_for(
            asyncio.open_connection(TARGET_HOST, TARGET_PORT), CONNECT_TIMEOUT)
    except (OSError, asyncio.TimeoutError):
        client_w.close()  # app not up yet: the caller sees a dropped connection and retries
        return
    await asyncio.gather(pipe(client_r, target_w), pipe(target_r, client_w))


async def main() -> None:
    server = await asyncio.start_server(handle, LISTEN_HOST, LISTEN_PORT)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
