import asyncio
import json
import struct
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from insights import MyServer, frame, handshake
from variables import load

REQUEST = (b"GET / HTTP/1.1\r\nHost: localhost:12345\r\nUpgrade: websocket\r\n"
           b"Connection: keep-alive, Upgrade\r\nOrigin: http://localhost:8000\r\n"
           b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")


def masked(first, data=b""):
    mask = b"abcd"
    size = len(data)
    length = bytes([128 + size]) if size < 126 else struct.pack("!BH", 254, size)
    return bytes([first]) + length + mask + bytes(
        b ^ mask[i % 4] for i, b in enumerate(data))


class ChatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        defaults = patch("insights.config", load(None))
        defaults.start()
        self.addCleanup(defaults.stop)
        self.chat = MyServer(0)
        self.server = await self.chat.listener()
        self.port = self.server.sockets[0].getsockname()[1]
        self.writers = []

    async def asyncTearDown(self):
        self.server.close()
        for writer in self.writers:
            writer.close()
            await writer.wait_closed()
        await asyncio.gather(*list(self.chat.connections.values()))
        await self.server.wait_closed()

    async def connect(self, request=REQUEST, status=b"101", extra=b""):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.writers.append(writer)
        writer.write(request[:10])
        await asyncio.sleep(0)
        writer.write(request[10:] + extra)
        reply = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
        self.assertEqual(reply.split()[1], status)
        if status == b"101":
            self.assertIn(b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", reply)
        return reader, writer

    async def expect(self, reader, packet):
        self.assertEqual(await asyncio.wait_for(reader.readexactly(len(packet)), 2), packet)

    async def test_handshake(self):
        await self.connect(REQUEST.replace(b"localhost:8000", b"example.org"), b"403")
        await self.connect(REQUEST.replace(b"13\r", b"12\r"), b"426")
        await self.connect(REQUEST.replace(b"dGhl", b"!!!!"), b"400")

    async def test_broadcast(self):
        a, writer = await self.connect(extra=masked(137, b"x"))
        await self.expect(a, b"\x8a\x01x")
        b, _ = await self.connect()
        data = json.dumps({"name": "Zoë", "data": "🚀" * 2000}, ensure_ascii=False).encode()
        split = data.index(b"\xf0") + 1
        packet = masked(1, data[:split]) + masked(137) + masked(128, data[split:])
        writer.write(packet[:1])
        await asyncio.sleep(0)
        writer.write(packet[1:])
        await self.expect(a, b"\x8a\x00")
        for reader in (a, b):
            await self.expect(reader, struct.pack("!BBH", 129, 126, len(data)) + data)
        writer.write(masked(136, b"\x03\xe8bye"))
        await self.expect(a, b"\x88\x05\x03\xe8bye")

    async def test_history_files_and_live_delivery(self):
        with patch("insights.config.history_messages", 2):
            reader, writer = await self.connect()
            text = json.dumps({"name": "Ada", "data": "👋"}, ensure_ascii=False).encode()
            file = struct.pack("!HH", 3, 5) + b"AdaA.txt" + bytes(range(256))
            for opcode, data in [(1, text), (2, file), (1, text)]:
                writer.write(masked(opcode, data[:6]) + masked(128, data[6:]))
                await self.expect(reader, frame(opcode, data))
            newcomer, _ = await self.connect()
            await self.expect(newcomer, frame(2, file) + frame(1, text))
            writer.write(masked(129, text))
            await self.expect(newcomer, frame(1, text))
            with patch("insights.config.history_bytes", len(frame(1, text))):
                self.chat.remember(frame(1, text))
                self.assertEqual(len(self.chat.history), 1)

    async def test_rejections(self):
        for packet, code in [
            (b"\x81\x00", 1002), (masked(128), 1002), (masked(9), 1002),
            (masked(193), 1002), (masked(136, b"x"), 1002),
            (masked(136, b"\x03\xed"), 1002), (masked(129, b"\xff"), 1007),
            (masked(130, struct.pack("!HH", 1, 4) + b"A../x"), 1008),
            (masked(130), 1003), (masked(129, b"{}"), 1008),
            (b"\x81\xfe\x00\x01", 1002), (b"\x81\xfe\x80\x01", 1009),
            (b"\x81\xff" + struct.pack("!Q", 65536), 1009),
        ]:
            with self.subTest(packet=packet):
                reader, writer = await self.connect()
                writer.write(packet)
                await self.expect(reader, struct.pack("!BBH", 136, 2, code))

    def test_length_boundaries(self):
        for size, header in [(125, b"\x7d"), (126, b"\x7e\x00\x7e"),
                             (65535, b"\x7e\xff\xff"),
                             (65536, b"\x7f" + struct.pack("!Q", 65536))]:
            data = bytes(size)
            self.assertEqual(frame(1, data), b"\x81" + header + data)

class SettingsTests(unittest.TestCase):
    def test_overrides(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "local.json"
            path.write_text(json.dumps({
                "port": 9001, "websocket_url": "ws://chat.example:9001/chat",
                "allowed_hosts": ["chat.example"],
                "allowed_origins": ["https://app.example"],
            }))
            with patch("insights.config", load(path)):
                self.assertEqual(MyServer().port, 9001)
                request = REQUEST.replace(b"GET / ", b"GET /chat ")
                request = request.replace(b"localhost:12345", b"chat.example:9001")
                self.assertIn(b"403", handshake(request))
                request = request.replace(b"http://localhost:8000", b"https://app.example")
                self.assertTrue(handshake(request).startswith(b"HTTP/1.1 101"))
                with self.assertRaises(ValueError):
                    handshake(request.replace(b"chat.example", b"wrong.example"))
            for bad in [{"port": 65536}, {"max_connections": 0}, {"typo": 1}]:
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    load(path)


class TLSTests(unittest.IsolatedAsyncioTestCase):
    async def test_https_and_wss(self):
        import shutil
        import ssl
        import subprocess
        import threading
        from http.client import HTTPSConnection
        from serve_client import ClientServer

        if not shutil.which("openssl"):
            self.skipTest("OpenSSL CLI needed to create a temporary certificate")
        with TemporaryDirectory() as directory:
            settings = load(None)
            settings.tls_enabled = True
            settings.tls_cert = str(Path(directory) / "server.crt")
            settings.tls_key = str(Path(directory) / "server.key")
            settings.web_port = 0
            settings.websocket_url = "wss://127.0.0.1:12345/"
            settings.allowed_origins = ["https://localhost:8000"]
            conf = Path(directory) / "openssl.cnf"
            conf.write_text("[req]\ndistinguished_name=dn\nx509_extensions=ext\n"
                            "[dn]\n[ext]\nsubjectAltName=IP:127.0.0.1\n")
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                            "-nodes", "-days", "1", "-subj", "/CN=localhost",
                            "-config", str(conf), "-keyout", settings.tls_key,
                            "-out", settings.tls_cert], check=True, capture_output=True)
            context = ssl.create_default_context(cafile=settings.tls_cert)
            with ClientServer(settings) as http:
                worker = threading.Thread(target=http.handle_request, daemon=True)
                worker.start()
                client = HTTPSConnection(*http.server_address, context=context, timeout=3)
                client.request("GET", "/config.json")
                public = json.load(client.getresponse())
                client.close()
                worker.join(3)
                self.assertEqual(public["url"], settings.websocket_url)
                self.assertEqual(set(public), {"url", "history", "nameLimit", "dataLimit",
                                        "fileLimit", "messageLimit", "historyBytes"})
            with patch("insights.config", settings):
                async with await MyServer(0).listener() as server:
                    reader, writer = await asyncio.open_connection(
                        *server.sockets[0].getsockname(), ssl=context)
                    writer.write(REQUEST.replace(b"http://", b"https://") + masked(137))
                    reply = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
                    self.assertTrue(reply.startswith(b"HTTP/1.1 101"))
                    self.assertEqual(await asyncio.wait_for(reader.readexactly(2), 3),
                                     b"\x8a\x00")
                    writer.write(masked(136))
                    self.assertEqual(await asyncio.wait_for(reader.readexactly(2), 3),
                                     b"\x88\x00")
                    writer.close()
                    await writer.wait_closed()
