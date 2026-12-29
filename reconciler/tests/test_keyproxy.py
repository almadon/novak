import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "keyproxy"))
import proxy  # noqa: E402


class ProxyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.keys = Path(tmp.name) / "api-keys.txt"
        self.keys.write_text("# comment\nalpha-key\n\nbeta-key\n")
        internal = Path(tmp.name) / "internal-key"
        internal.write_text("internal-key-value\n")
        self.seen, self.dropped = [], asyncio.Event()
        self.upstream = await asyncio.start_server(self.engine, "127.0.0.1", 0)
        proxy.KEYS_FILE, proxy.UPSTREAM_KEY_FILE = str(self.keys), str(internal)
        proxy.UPSTREAM_HOST, proxy.UPSTREAM_PORT = "127.0.0.1", self.upstream.sockets[0].getsockname()[1]
        proxy._keys_cache = (None, [])
        proxy._in_flight, proxy._last_use = 0, None
        self.server = await asyncio.start_server(proxy.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        for server in (self.server, self.upstream):
            server.close()

    async def engine(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        length = [int(l.split(b":")[1]) for l in head.lower().split(b"\r\n") if l.startswith(b"content-length")]
        body = await reader.readexactly(length[0]) if length else b""
        self.seen.append((head, body))
        if b" /slow " in head:   # streams once, then waits to be hung up on
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\ndata: one\n\n")
            await writer.drain()
            await reader.read()
            self.dropped.set()
        else:   # keeps the connection open, as a server that ignores "Connection: close" would
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            await writer.drain()
            await reader.read()
        writer.close()

    async def send(self, raw: bytes) -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(raw)
        await writer.drain()
        data = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        return data

    def request(self, path="/v1/models", auth="Authorization: Bearer alpha-key", body=b""):
        lines = [f"POST {path} HTTP/1.1", "Host: x"]
        if auth:
            lines.append(auth)
        lines.append(f"Content-Length: {len(body)}")
        return ("\r\n".join(lines) + "\r\n\r\n").encode() + body

    async def test_any_listed_key_is_accepted_and_replaced(self):
        for auth in ("Authorization: Bearer alpha-key", "x-api-key: beta-key"):
            reply = await self.send(self.request(auth=auth, body=b'{"a":1}'))
            self.assertIn(b"200 OK", reply)
            self.assertTrue(reply.endswith(b"ok"))
            head, body = self.seen[-1]
            self.assertIn(b"authorization: Bearer internal-key-value", head)
            self.assertNotIn(b"alpha-key", head)
            self.assertNotIn(b"beta-key", head)
            self.assertEqual(body, b'{"a":1}')

    async def test_other_keys_never_reach_the_engine(self):
        for auth in ("Authorization: Bearer nope", "Authorization: Bearer # comment",
                     "Authorization: Bearer internal-key-value", ""):
            self.assertIn(b"401", await self.send(self.request(auth=auth)))
        self.assertEqual(self.seen, [])

    async def test_a_second_request_on_the_connection_is_not_forwarded(self):
        reply = await self.send(self.request() + self.request(auth="Authorization: Bearer nope"))
        self.assertIn(b"connection: close", reply)
        self.assertEqual(len(self.seen), 1)

    async def test_removing_a_key_revokes_it_without_a_restart(self):
        self.assertIn(b"200 OK", await self.send(self.request()))
        self.keys.write_text("beta-key\n")
        self.assertIn(b"401", await self.send(self.request()))

    async def test_no_key_file_accepts_nothing(self):
        os.remove(self.keys)
        self.assertIn(b"401", await self.send(self.request()))

    async def activity_now(self):
        server = await asyncio.start_server(proxy.activity, "127.0.0.1", 0)
        self.addCleanup(server.close)
        reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
        writer.write(b"GET /activity HTTP/1.1\r\nHost: x\r\n\r\n")
        data = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        return json.loads(data.split(b"\r\n\r\n", 1)[1])

    async def test_activity_counts_running_and_finished_requests_only(self):
        await self.send(b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n")
        await self.send(self.request(auth="Authorization: Bearer nope"))
        self.assertEqual(await self.activity_now(), {"in_flight": 0, "last_use": None})
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(self.request(path="/slow"))
        await asyncio.wait_for(reader.readuntil(b"data: one\n\n"), 5)
        self.assertEqual((await self.activity_now())["in_flight"], 1)
        writer.close()
        await asyncio.wait_for(self.dropped.wait(), 5)
        now = await self.activity_now()
        self.assertEqual(now["in_flight"], 0)
        self.assertIsNotNone(now["last_use"])

    async def test_health_is_open(self):
        self.assertIn(b"200 OK", await self.send(b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n"))

    async def test_streams_and_hangs_up_on_the_engine_when_the_client_does(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(self.request(path="/slow"))
        await asyncio.wait_for(reader.readuntil(b"data: one\n\n"), 5)
        writer.close()
        await asyncio.wait_for(self.dropped.wait(), 5)


if __name__ == "__main__":
    unittest.main()
