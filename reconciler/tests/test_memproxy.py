import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "keyproxy"), str(ROOT / "memproxy")]
import memproxy  # noqa: E402

B = "/v1/default/banks"


class PermittedTests(unittest.TestCase):
    def setUp(self):
        memproxy.BANKS = "tmeuze, household"

    def test_memory_calls_in_the_named_banks(self):
        for method, path in (("POST", "/tmeuze/memories"), ("POST", "/household/memories/recall"),
                             ("POST", "/tmeuze/reflect"), ("GET", "/tmeuze/operations/ab-1"),
                             ("GET", "/tmeuze/mental-models"), ("PUT", "/tmeuze")):
            self.assertTrue(memproxy.permitted(method, B + path), (method, path))

    def test_everything_else_is_refused(self):
        for method, path in (("POST", "/ushy/memories/recall"), ("GET", ""), ("GET", "/tmeuze2/profile"),
                             ("DELETE", "/tmeuze"), ("DELETE", "/tmeuze/memories"), ("POST", "/tmeuze/clone"),
                             ("POST", "/tmeuze/webhooks"), ("POST", "/tmeuze/aliases"),
                             ("GET", "/tmeuze/export"), ("GET", "/tmeuze/memories/../../ushy/profile"),
                             ("GET", "/tmeuze/memories/%2e%2e"), ("POST", "/tmeuze//memories")):
            self.assertFalse(memproxy.permitted(method, B + path), (method, path))
        for path in ("/mcp/ushy/", "/v1/default/chunks/x", "/metrics", "/v1/default/knowledge-banks/tmeuze"):
            self.assertFalse(memproxy.permitted("GET", path), path)


class ProxyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.seen = []
        self.upstream = await asyncio.start_server(self.engine, "127.0.0.1", 0)
        memproxy.KEY, memproxy.BANKS, memproxy.UPSTREAM_KEY = "client-key", "tmeuze", "tenant-key"
        memproxy.UPSTREAM_HOST, memproxy.UPSTREAM_PORT = "127.0.0.1", self.upstream.sockets[0].getsockname()[1]
        self.server = await asyncio.start_server(memproxy.handle, "127.0.0.1", 0)
        self.addCleanup(self.upstream.close)
        self.addCleanup(self.server.close)

    async def engine(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        self.seen.append(head.lower())
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        await writer.drain()
        writer.close()

    async def send(self, path, key="client-key", method="POST"):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.sockets[0].getsockname()[1])
        auth = f"Authorization: Bearer {key}\r\n" if key else ""
        writer.write(f"{method} {path} HTTP/1.1\r\nHost: x\r\n{auth}Content-Length: 0\r\n\r\n".encode())
        answer = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        return int(answer.split()[1])

    async def test_the_key_is_swapped_and_the_client_key_goes_no_further(self):
        self.assertEqual(await self.send(B + "/tmeuze/memories"), 200)
        self.assertIn(b"authorization: bearer tenant-key", self.seen[0])
        self.assertNotIn(b"client-key", self.seen[0])

    async def test_refusals_never_reach_the_engine(self):
        self.assertEqual(await self.send(B + "/tmeuze/memories", key="tenant-key"), 401)
        self.assertEqual(await self.send(B + "/tmeuze/memories", key=""), 401)
        self.assertEqual(await self.send(B + "/ushy/memories"), 403)
        self.assertEqual(self.seen, [])

    async def test_without_a_key_set_nothing_is_accepted(self):
        memproxy.KEY = "set-in-keychain"
        self.assertEqual(await self.send(B + "/tmeuze/memories", key="set-in-keychain"), 401)

    async def test_the_version_probe_needs_no_key(self):
        self.assertEqual(await self.send("/version", key="", method="GET"), 200)


if __name__ == "__main__":
    unittest.main()
