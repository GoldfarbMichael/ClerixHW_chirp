"""The Chrome connection, against a small local server."""

import asyncio
import gzip

import httpx
import pytest

from app.chirp.browser import HEADERS, ChromeTransport


async def test_sends_our_headers_and_unpacks_the_answer():
    seen = []

    async def serve(reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        seen.append((head, await reader.readexactly(7)))
        body = gzip.compress(b'{"ok":true}')
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n")
        writer.write(b"Content-Encoding: gzip\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    async with httpx.AsyncClient(headers=HEADERS, transport=ChromeTransport(None, 5)) as http:
        answer = await http.post(f"{url}/a?q=%23x", json={"a": 1})
    server.close()
    assert answer.json() == {"ok": True}
    head, body = seen[0]
    assert head.startswith("POST /a?q=%23x HTTP/1.1") and body == b'{"a":1}'
    assert "Chrome/159" in head and "python" not in head.lower()


async def test_a_failed_connection_is_a_transport_error():
    async with httpx.AsyncClient(transport=ChromeTransport(None, 2)) as http:
        with pytest.raises(httpx.TransportError):
            await http.get("http://127.0.0.1:1/")
