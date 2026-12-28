"""Development HTTP server exposing only browser-facing settings."""
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from variables import config, server_context


class ClientHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/config.json":
            return super().do_GET()
        settings = self.server.settings
        data = json.dumps({
            "url": settings.websocket_url,
            "nameLimit": settings.max_name_chars,
            "dataLimit": settings.max_data_chars,
            "fileLimit": settings.max_file_bytes,
            "messageLimit": settings.max_message_bytes,
            "historyBytes": settings.history_bytes,
            "history": settings.history_rows,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ClientServer(ThreadingHTTPServer):
    def __init__(self, settings):
        self.settings = settings
        self.context = server_context(settings)
        self.timeout_seconds = settings.handshake_seconds
        directory = Path(__file__).resolve().parent / "ClientSite"
        handler = partial(ClientHandler, directory=str(directory))
        super().__init__((settings.web_host, settings.web_port), handler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(self.timeout_seconds)
        if self.context:
            # Perform the handshake on first read in the worker thread.
            sock = self.context.wrap_socket(sock, server_side=True,
                                            do_handshake_on_connect=False)
        return sock, address


if __name__ == "__main__":
    with ClientServer(config) as server:
        scheme = "https" if config.tls_enabled else "http"
        print(f"{scheme}://{config.web_host}:{config.web_port}/View/index.html")
        server.serve_forever()
