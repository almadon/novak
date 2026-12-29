#!/usr/bin/env python3
"""
A key check in front of Keyhole, which accepts a single key.

Clients present any key from the same file llama.cpp reads (one per line). A request that passes is
forwarded with Keyhole's own key in its place, so no client key reaches Keyhole or its log, and switching
engines changes no client. The file is read again when it changes: removing a line revokes that key.

One request per connection, both ways, so no request can follow a checked one unchecked. The reply is
passed on as it arrives, which keeps streaming, and a client that goes away closes the upstream
connection, which stops the generation.

A second port, not published, says whether the model is in use, so passive work such as ingest can wait.
"""
import asyncio
import hmac
import json
import os
import time

KEYS_FILE = os.environ.get("KEYPROXY_KEYS_FILE", "/appconfig/api-keys.txt")
UPSTREAM_KEY_FILE = os.environ.get("KEYPROXY_UPSTREAM_KEY_FILE", "/keyhole-data/internal-key")
UPSTREAM_HOST = os.environ.get("KEYPROXY_UPSTREAM_HOST", "keyhole-engine")
UPSTREAM_PORT = int(os.environ.get("KEYPROXY_UPSTREAM_PORT", "8000"))
LISTEN_PORT = int(os.environ.get("KEYPROXY_PORT", "8000"))
ACTIVITY_PORT = int(os.environ.get("KEYPROXY_ACTIVITY_PORT", "8001"))
OPEN_PATHS = ("/health", "/v1/health")   # open on llama.cpp too
MAX_HEAD = 64 * 1024
HEAD_TIMEOUT = 30

_keys_cache = (None, [])

# Requests being answered, and when the last one ended. Only checked POSTs count: health checks and model
# lists are not use of the model.
_in_flight = 0
_last_use = None


def client_keys() -> list:
    """The accepted keys. An unreadable file accepts none."""
    global _keys_cache
    try:
        stat = os.stat(KEYS_FILE)
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if stamp != _keys_cache[0]:
            with open(KEYS_FILE, encoding="utf-8") as f:
                lines = [line.strip() for line in f]
            _keys_cache = (stamp, [k.encode() for k in lines if k and not k.startswith("#")])
    except (OSError, UnicodeDecodeError):
        _keys_cache = (None, [])
    return _keys_cache[1]


def presented_key(headers: list) -> bytes:
    for name, value in headers:
        if name == b"authorization" and value[:7].lower() == b"bearer ":
            return value[7:].strip()
    for name, value in headers:
        if name == b"x-api-key":
            return value
    return b""


def allowed(key: bytes) -> bool:
    found = False
    for known in client_keys():   # every key is compared, so timing does not say which one matched
        found |= hmac.compare_digest(key, known)
    return found


async def reply(writer, status: str, message: str):
    body = ('{"error":{"message":"%s","type":"proxy_error","code":null}}' % message).encode()
    writer.write(f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                 f"Connection: close\r\n\r\n".encode() + body)
    await writer.drain()


async def read_head(reader):
    head = await reader.readuntil(b"\r\n\r\n")
    first, *lines = head[:-4].split(b"\r\n")
    headers = []
    for line in lines:
        name, sep, value = line.partition(b":")
        if not sep or name != name.strip():
            raise ValueError("bad header")
        headers.append((name.lower(), value.strip()))
    return first, headers


async def copy_body(reader, writer, headers):
    """Forwards exactly the request's body and nothing after it."""
    values = dict(headers)
    if b"chunked" in values.get(b"transfer-encoding", b"").lower():
        while True:
            line = await reader.readuntil(b"\r\n")
            size = int(line.split(b";")[0], 16)
            writer.write(line)
            if size == 0:
                while line != b"\r\n":   # trailers, ending with a blank line
                    line = await reader.readuntil(b"\r\n")
                    writer.write(line)
                break
            writer.write(await reader.readexactly(size + 2))
            await writer.drain()
    else:
        left = int(values.get(b"content-length", b"0"))
        while left > 0:
            data = await reader.read(min(left, 65536))
            if not data:
                raise ConnectionError("client closed mid-body")
            writer.write(data)
            await writer.drain()
            left -= len(data)
    await writer.drain()


def rebuild(first: bytes, headers: list, drop: tuple, add: list) -> bytes:
    kept = [n + b": " + v for n, v in headers if n not in drop]
    return b"\r\n".join([first, *kept, *add]) + b"\r\n\r\n"


async def relay(upstream_reader, writer):
    first, headers = await read_head(upstream_reader)
    writer.write(rebuild(first, headers, (b"connection", b"keep-alive"), [b"connection: close"]))
    values = dict(headers)
    length = values.get(b"content-length")
    left = int(length) if length is not None else None
    chunked = b"chunked" in values.get(b"transfer-encoding", b"").lower()
    tail = b""
    while left is None or left > 0:
        data = await upstream_reader.read(65536 if left is None else min(left, 65536))
        if not data:
            break
        writer.write(data)
        await writer.drain()
        if left is not None:
            left -= len(data)
        elif chunked:
            tail = (tail + data)[-7:]
            if tail.endswith(b"\r\n0\r\n\r\n") or tail == b"0\r\n\r\n":
                break
    await writer.drain()


async def client_gone(reader):
    while await reader.read(65536):   # anything sent after the request is discarded, never forwarded
        pass


async def forward(reader, writer, first, headers):
    try:
        with open(UPSTREAM_KEY_FILE, "rb") as f:
            upstream_key = f.read().strip()
        upstream_reader, upstream_writer = await asyncio.open_connection(UPSTREAM_HOST, UPSTREAM_PORT, limit=MAX_HEAD)
    except OSError:
        await reply(writer, "503 Service Unavailable", "the model server is not ready")
        return
    try:
        if dict(headers).get(b"expect", b"").lower() == b"100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        upstream_writer.write(rebuild(
            first, headers,
            (b"authorization", b"x-api-key", b"connection", b"keep-alive", b"proxy-authorization", b"expect"),
            [b"authorization: Bearer " + upstream_key, b"connection: close"]))
        await copy_body(reader, upstream_writer, headers)
        answer = asyncio.create_task(relay(upstream_reader, writer))
        gone = asyncio.create_task(client_gone(reader))
        done, pending = await asyncio.wait({answer, gone}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            task.result()
    finally:
        upstream_writer.close()


async def handle(reader, writer):
    try:
        first, headers = await asyncio.wait_for(read_head(reader), HEAD_TIMEOUT)
        method, target, _version = first.split(b" ")
        path = target.split(b"?")[0].decode("latin-1")
        opened = method in (b"GET", b"HEAD") and path in OPEN_PATHS
        if not opened and not allowed(presented_key(headers)):
            await reply(writer, "401 Unauthorized", "Invalid API key")
            return
        lengths = [v for n, v in headers if n == b"content-length"]
        if len(lengths) > 1 or (lengths and any(n == b"transfer-encoding" for n, _ in headers)):
            await reply(writer, "400 Bad Request", "ambiguous request length")
            return
        global _in_flight, _last_use
        counted = method == b"POST"
        _in_flight += counted
        try:
            await forward(reader, writer, first, headers)
        finally:
            if counted:
                _in_flight -= 1
                _last_use = time.time()
    except (ValueError, asyncio.LimitOverrunError):
        try:
            await reply(writer, "400 Bad Request", "bad request")
        except ConnectionError:
            pass
    except (ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()


async def activity(reader, writer):
    """Any request is answered with the counts: nothing in them is private enough to need a key."""
    try:
        await asyncio.wait_for(read_head(reader), HEAD_TIMEOUT)
        body = json.dumps({"in_flight": _in_flight, "last_use": _last_use}).encode()
        writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                     f"Connection: close\r\n\r\n".encode() + body)
        await writer.drain()
    except (ValueError, asyncio.LimitOverrunError, ConnectionError, asyncio.IncompleteReadError,
            asyncio.TimeoutError):
        pass
    finally:
        writer.close()


async def main():
    server = await asyncio.start_server(handle, "0.0.0.0", LISTEN_PORT, limit=MAX_HEAD)
    await asyncio.start_server(activity, "0.0.0.0", ACTIVITY_PORT, limit=MAX_HEAD)
    print(f"keyproxy: listening on {LISTEN_PORT}, {len(client_keys())} client key(s)", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
