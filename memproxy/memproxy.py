#!/usr/bin/env python3
"""
A bank limit in front of Hindsight, for a client that must not hold its shared key.

Hindsight has one key and it opens every bank. This gives a client (Hermes) its own key, which reaches only
the banks named in MEMPROXY_BANKS and only the calls listed below; everything else is refused. The request
goes on with Hindsight's key in place of the client's.

The HTTP handling is the model key proxy's (keyproxy/proxy.py): one request per connection, both ways.
"""
import asyncio
import hmac
import os
import re

import proxy as http

KEY = os.environ.get("MEMPROXY_KEY", "")
BANKS = os.environ.get("MEMPROXY_BANKS", "")
UPSTREAM_KEY = os.environ.get("MEMPROXY_UPSTREAM_KEY", "")
UPSTREAM_HOST = os.environ.get("MEMPROXY_UPSTREAM_HOST", "hindsight")
UPSTREAM_PORT = int(os.environ.get("MEMPROXY_UPSTREAM_PORT", "8888"))
LISTEN_PORT = int(os.environ.get("MEMPROXY_PORT", "8000"))

PLACEHOLDERS = ("", "set-in-keychain", "EDIT-ME", "changeme")
OPEN_PATHS = ("/health", "/version", "/v1/version")   # say nothing about any bank

ID = r"[A-Za-z0-9_-]+"
# What a memory client does inside a bank. Not listed, so refused: deleting, cloning, transfer, import and
# export, webhooks (they send data elsewhere), aliases, and anything a newer Hindsight adds.
CALLS = [(methods, re.compile(path)) for methods, path in (
    (("PUT", "PATCH"), r""),
    (("POST",), r"/(memories|memories/recall|reflect)"),
    (("GET",), r"/(memories/list|profile|config|tags|stats|mental-models|operations)"),
    (("GET",), rf"/(memories|mental-models|operations)/{ID}"),
    (("PUT",), r"/profile"),
    (("POST",), rf"/operations/{ID}/retry"),
)]
BANK_PATH = re.compile(rf"/v1/default/banks/({ID})(/.*)?")


def banks() -> set:
    return {b.strip() for b in BANKS.split(",") if b.strip()}


def permitted(method: str, path: str) -> bool:
    """Paths are matched as sent: nothing that could be read two ways (%, .., //) gets through."""
    if "%" in path or ".." in path or "//" in path:
        return False
    match = BANK_PATH.fullmatch(path)
    if not match or match.group(1) not in banks():
        return False
    rest = match.group(2) or ""
    return any(method in methods and pattern.fullmatch(rest) for methods, pattern in CALLS)


async def forward(reader, writer, first, headers):
    try:
        upstream_reader, upstream_writer = await asyncio.open_connection(
            UPSTREAM_HOST, UPSTREAM_PORT, limit=http.MAX_HEAD)
    except OSError:
        await http.reply(writer, "503 Service Unavailable", "the memory engine is not ready")
        return
    try:
        if dict(headers).get(b"expect", b"").lower() == b"100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        upstream_writer.write(http.rebuild(
            first, headers,
            (b"authorization", b"x-api-key", b"connection", b"keep-alive", b"proxy-authorization", b"expect"),
            [b"authorization: Bearer " + UPSTREAM_KEY.encode(), b"connection: close"]))
        await http.copy_body(reader, upstream_writer, headers)
        await http.relay(upstream_reader, writer)
    finally:
        upstream_writer.close()


async def handle(reader, writer):
    try:
        first, headers = await asyncio.wait_for(http.read_head(reader), http.HEAD_TIMEOUT)
        method, target, _version = first.split(b" ")
        method, path = method.decode("latin-1"), target.split(b"?")[0].decode("latin-1")
        if not (method == "GET" and path in OPEN_PATHS):
            key = http.presented_key(headers)
            if KEY in PLACEHOLDERS or not hmac.compare_digest(key, KEY.encode()):
                await http.reply(writer, "401 Unauthorized", "Invalid API key")
                return
            if not permitted(method, path):
                print(f"memproxy: refused {method} {path!r}", flush=True)
                await http.reply(writer, "403 Forbidden", "not allowed with this key")
                return
        lengths = [v for n, v in headers if n == b"content-length"]
        if len(lengths) > 1 or (lengths and any(n == b"transfer-encoding" for n, _ in headers)):
            await http.reply(writer, "400 Bad Request", "ambiguous request length")
            return
        await forward(reader, writer, first, headers)
    except (ValueError, asyncio.LimitOverrunError):
        try:
            await http.reply(writer, "400 Bad Request", "bad request")
        except ConnectionError:
            pass
    except (ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()


async def main():
    server = await asyncio.start_server(handle, "0.0.0.0", LISTEN_PORT, limit=http.MAX_HEAD)
    print(f"memproxy: listening on {LISTEN_PORT}, banks: {', '.join(sorted(banks())) or 'none'}, "
          f"key {'set' if KEY not in PLACEHOLDERS else 'NOT set, so everything is refused'}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
