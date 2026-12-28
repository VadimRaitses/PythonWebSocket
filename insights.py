"""RFC 6455 version 13 chat server using standard-library streams."""
import asyncio
from collections import deque
import base64
import hashlib
import json
import logging
import re
import struct
from contextlib import suppress

from variables import config, server_context

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TOKEN = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"


class Close(Exception):
    def __init__(self, code):
        self.code = code


def handshake(request):
    lines = request.decode("ascii").split("\r\n")
    if lines[0] != f"GET {config.path} HTTP/1.1":
        raise ValueError
    headers = {}
    for line in lines[1:-2]:
        name, colon, value = line.partition(":")
        name = name.lower()
        if not colon or not re.fullmatch(TOKEN, name) or re.search(r"[^\t -~]", value):
            raise ValueError
        if name in headers and name not in ("connection", "upgrade"):
            raise ValueError
        headers[name] = headers.get(name, "") + ("," if name in headers else "") + value.strip()

    def tokens(name):
        return {v.strip().lower() for v in headers[name].split(",")}

    host = re.fullmatch(r"(\[[0-9a-f:]+\]|[a-z0-9.-]+)(?::([0-9]{1,5}))?", headers["host"].lower())
    if not host or host[1].strip("[]") not in config.allowed_hosts:
        raise ValueError
    if host[2] and not 1 <= int(host[2]) <= 65535:
        raise ValueError
    if "upgrade" not in tokens("connection") or "websocket" not in tokens("upgrade"):
        raise ValueError
    if "transfer-encoding" in headers or "content-length" in headers:
        raise ValueError
    if headers.get("origin") not in config.allowed_origins:
        return b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n"
    if headers["sec-websocket-version"] != "13":
        return (b"HTTP/1.1 426 Upgrade Required\r\nSec-WebSocket-Version: 13\r\n"
                b"Upgrade: websocket\r\nConnection: close\r\n\r\n")
    key = headers["sec-websocket-key"]
    if len(base64.b64decode(key, validate=True)) != 16:
        raise ValueError
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest())
    return (b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")


def frame(opcode, data):
    size = len(data)
    if size < 126:
        length = bytes([size])
    elif size <= 65535:
        length = struct.pack("!BH", 126, size)
    else:
        length = struct.pack("!BQ", 127, size)
    return bytes([0x80 | opcode]) + length + data


async def read_frame(reader, used, kind):
    first, second = await reader.readexactly(2)
    final, opcode = bool(first & 128), first & 15
    size = second & 127
    if first & 112 or not second & 128 or opcode not in (0, 1, 2, 8, 9, 10):
        raise Close(1002)
    if opcode >= 8:
        if not final or size > 125:
            raise Close(1002)
    elif (opcode == 0) != bool(kind):
        raise Close(1002)
    if size >= 126:
        width = 2 if size == 126 else 8
        size = int.from_bytes(await reader.readexactly(width), "big")
        if size < (126 if width == 2 else 65536) or size >= 2**63:
            raise Close(1002)
    limit = (config.max_file_bytes + 4 + 4 * config.max_name_chars + 255
             if (opcode or kind) == 2 else config.max_message_bytes)
    if opcode < 8 and size + used > limit:
        raise Close(1009)
    mask = await reader.readexactly(4)
    data = await reader.readexactly(size)
    return final, opcode, bytes(b ^ mask[i % 4] for i, b in enumerate(data))


def utf8(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Close(1007) from None


def validate_close(data):
    if len(data) == 1:
        raise Close(1002)
    if data:
        code = int.from_bytes(data[:2], "big")
        if not (1000 <= code <= 1014 and code not in (1004, 1005, 1006)
                or 3000 <= code <= 4999):
            raise Close(1002)
        utf8(data[2:])


def chat_message(data):
    raw = utf8(data)
    try:
        obj = json.loads(raw)
        if not isinstance(obj, dict) or set(obj) != {"name", "data"}:
            raise Close(1008)
        for key, limit in (("name", config.max_name_chars), ("data", config.max_data_chars)):
            value = obj[key]
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise Close(1008)
        return json.dumps(obj, ensure_ascii=False).encode()
    except (ValueError, RecursionError):
        raise Close(1008) from None


def attachment(data):
    """Two network-order byte lengths, UTF-8 sender and filename, then file bytes."""
    if len(data) < 4:
        raise Close(1003)
    n, f = struct.unpack_from("!HH", data)
    start = 4 + n + f
    if start > len(data) or f > 255:
        raise Close(1008)
    name = utf8(data[4:4+n])
    filename = utf8(data[4+n:start])
    if (not name.strip() or len(name) > config.max_name_chars
            or not filename.strip() or filename in (".", "..")
            or re.search(r"[/\\\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", filename)):
        raise Close(1008)
    if len(data) - start > config.max_file_bytes:
        raise Close(1009)
    return data


async def send(writer, packet):
    if writer.is_closing():
        return
    writer.write(packet)
    try:
        await asyncio.wait_for(writer.drain(), config.write_seconds)
    except (OSError, asyncio.TimeoutError):
        writer.transport.abort()


class MyServer:
    def __init__(self, port=None):
        self.port = config.port if port is None else port
        self.clients = set()
        self.connections = {}
        self.history = deque()
        self.history_size = 0
        self.sequence = 0

    def remember(self, packet):
        self.sequence += 1
        self.history.append((self.sequence, packet))
        self.history_size += len(packet)
        while len(self.history) > config.history_messages or self.history_size > config.history_bytes:
            self.history_size -= len(self.history.popleft()[1])

    async def join(self, writer):
        # Catch up without holding the broadcast lock during network writes.
        cursor = self.history[0][0] - 1 if self.history else self.sequence
        while cursor < self.sequence:
            pending = [(i, p) for i, p in self.history if i > cursor]
            if not pending or pending[0][0] != cursor + 1:
                await send(writer, frame(8, struct.pack("!H", 1013)))
                return False
            for cursor, packet in pending:
                await send(writer, packet)
                if writer.is_closing():
                    return False
        # No await between checking the sequence and subscribing to live data.
        self.clients.add(writer)
        return True

    async def chat(self, reader, writer):
        parts = bytearray()
        kind = 0
        while True:
            final, opcode, data = await asyncio.wait_for(
                read_frame(reader, len(parts), kind), config.frame_seconds)
            if opcode == 8:
                validate_close(data)
                return data
            if opcode == 9:
                await send(writer, frame(10, data))
                continue
            if opcode == 10:
                continue
            if opcode:
                kind = opcode
            parts.extend(data)
            if final:
                packet = frame(kind, attachment(parts) if kind == 2 else chat_message(parts))
                kind = 0
                parts.clear()
                async with self.broadcast_lock:
                    self.remember(packet)
                    await asyncio.gather(*(send(peer, packet) for peer in self.clients))

    async def handle(self, reader, writer):
        if len(self.connections) >= config.max_connections:
            writer.close()
            return
        self.connections[writer] = asyncio.current_task()
        try:
            try:
                request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), config.handshake_seconds)
                response = handshake(request)
            except (ValueError, KeyError, asyncio.LimitOverrunError):
                response = b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n"
            await send(writer, response)
            if not response.startswith(b"HTTP/1.1 101 "):
                return
            if not await self.join(writer):
                return
            try:
                payload = await self.chat(reader, writer)
            except Close as error:
                payload = struct.pack("!H", error.code)
            except asyncio.TimeoutError:
                payload = struct.pack("!H", 1001)
            finally:
                self.clients.discard(writer)
            await send(writer, frame(8, payload))
        except (asyncio.IncompleteReadError, OSError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()
            self.connections.pop(writer, None)

    async def listener(self):
        self.broadcast_lock = asyncio.Lock()
        context = server_context(config)
        return await asyncio.start_server(
            self.handle, config.bind_host, self.port, limit=config.max_header_bytes,
            ssl=context, ssl_handshake_timeout=config.handshake_seconds if context else None,
        )

    async def start(self):
        async with await self.listener() as server:
            logging.info("Listening on %s:%d", config.bind_host, self.port)
            try:
                await server.serve_forever()
            finally:
                for writer in self.clients:
                    writer.write(frame(8, struct.pack("!H", 1001)))
                self.clients.clear()
                tasks = list(self.connections.values())
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    def run(self):
        asyncio.run(self.start())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        MyServer().run()
    except KeyboardInterrupt:
        pass
