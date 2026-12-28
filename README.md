# PythonWebSocket

Local browser chat using only Python’s standard library. The server implements RFC 6455 handshakes,
framing, fragmentation, ping/pong and closing connections.

![Campfire chat showing two participants exchanging greetings in General](Screenshot%202026-12-28%20at%2018.33.24.png)

## Quick start with Docker Compose

With Docker Compose v2 and Make installed, run `make up`. Once the services
start, open [the chat](http://127.0.0.1:8000/View/index.html) in two tabs.
If the first load is empty, check `make logs` for the listening message and reload.

| Command | Purpose |
| --- | --- |
| `make build` | Build the shared Python image tagged `pythonwebsocket:local` |
| `make up` | Build and start the web and WebSocket containers in the background |
| `make logs` | Follow both logs. Ctrl+C leaves the containers running |
| `make down` | Stop and remove the Compose stack |
| `make config` | Show resolved Compose settings |
| `make test` | Run the test suite with local Python |

Compose binds both services to all interfaces inside their containers via
`CHAT_BIND_HOST` and `CHAT_WEB_HOST`. Published ports default to host loopback.
The containers mount `variables/` read-only. Local settings and certificates
are excluded from the image. Make passes your user and group IDs so the
containers can read owner-only keys. Run Make as a regular user.

If you change the listener ports in JSON, match them in Compose. For the
custom port example below, run `WS_PORT=9001 WEB_PORT=8080 make up`.
After editing mounted settings or certificates, run `make down` then `make up`.

## Run locally without Docker

From the repository root with Python 3.9 or newer, run

```sh
python3 insights.py
```

Alternatively, run `python3 UI.py` with Tk installed and click Start server.

In another terminal from the same directory, run

```sh
python3 serve_client.py
```

Open http://127.0.0.1:8000/View/index.html in two tabs. Reload after restarting
the server. Direct file access fails the browser origin check.

## Enable HTTPS and WSS

Both listeners support native TLS 1.2 or newer through Python’s `ssl` module.
Plain HTTP and WS remain the defaults for local development.

1. For local testing, run `make cert` with OpenSSL supporting `-addext`.
   It creates a 30-day self-signed certificate for localhost and 127.0.0.1
   in `variables/certs/` and refuses to overwrite existing files.
2. Merge the following settings into `variables/local.json` for the default ports.

```json
{
  "tls_enabled": true,
  "tls_cert": "certs/server.crt",
  "tls_key": "certs/server.key",
  "websocket_url": "wss://127.0.0.1:12345/",
  "allowed_origins": ["https://127.0.0.1:8000"]
}
```

3. Restart both services. Open [the HTTPS chat](https://127.0.0.1:8000/View/index.html).
   For a self-signed certificate, explicitly trust the public certificate in a
   development browser profile or use a certificate from a trusted local CA.
   WSS may fail silently if the certificate is untrusted. Keep verification enabled.

Certificate paths resolve relative to `variables/`. Use a PEM certificate chain
and matching private key. Keep the key private and outside `ClientSite/`.
For a custom domain, include it in the certificate subject alternative names,
update the URL and both allowlists, and use the exact HTTPS page origin.
Missing or mismatched keys prevent startup. For TLS termination at a reverse
proxy, leave native TLS disabled and set the public URL to `wss://`.

## Configuration

Both servers and the Tk launcher read [variables/defaults.json](variables/defaults.json).
Create `variables/local.json` with only the keys you want to override. Git ignores
this file. Restart both processes and reload the browser after changes.

For example, to change both ports and use a custom WebSocket path, use

```json
{
  "port": 9001,
  "web_port": 8080,
  "websocket_url": "ws://127.0.0.1:9001/chat",
  "allowed_origins": ["http://127.0.0.1:8080"],
  "max_connections": 32
}
```

Open http://127.0.0.1:8080/View/index.html for this example.

- `bind_host` and `port` control the WebSocket listener. `web_host` and
  `web_port` control the development HTTP server.
- `websocket_url` is the browser-facing address. Its path must reach the
  WebSocket listener unchanged. Keep the public port in sync with the listener
  unless a proxy maps them.
- `allowed_hosts` contains lowercase WebSocket hostnames or IPs without ports.
  `allowed_origins` contains exact browser origins including scheme and any
  nondefault port, without a trailing slash. Update both when changing domains.
- Size, character, connection, history and timeout settings use positive integers.
  The client server exposes only the URL, character limits and history size at
  `/config.json`. A plain static file server needs to provide that endpoint too.

## Campfire chat

Edit your display name, type a message and press Enter. Shift+Enter adds a line.
The smile button opens the emoji picker. The paperclip sends the selected file
immediately to everyone in the room. Click a filename to download it. Files are
untrusted and are never previewed or scanned by the server.

New connections receive recent messages and files oldest first, then live
traffic. Anyone who joins can read the retained history. It lives in memory in
one server instance and disappears when the process exits.

| Setting | Default | Purpose |
| --- | ---: | --- |
| `history_messages` | 50 | Latest messages to replay, including attachments |
| `history_bytes` | 8388608 | Retained frame budget. Oldest entries are evicted first |
| `history_rows` | 500 | Maximum visible messages per browser tab |
| `max_file_bytes` | 1048576 | Maximum raw bytes per attachment |

Set these in `variables/local.json`. The browser also applies the byte budget
to its transcript, keeping at least the latest message. Choose a history budget
larger than a single attachment including metadata if files should be replayed.

## Chat protocol and default limits

Send a text message such as `{"name":"Ada","data":"Hello"}` to
`ws://127.0.0.1:12345`. Every participant including the sender receives it.
Both fields must be nonblank strings. Names allow 64 characters and messages
4096, with a 32 KiB incoming text message limit. Up to 64 participants
can join. Only origins http://127.0.0.1:8000 and http://localhost:8000 are accepted.

TLS encrypts traffic. This demo has no authentication or per-user rate limits. Local programs
can supply their own Origin header and nicknames are unverified. Keep it local.

Run `python3 -m unittest -v` for raw TCP integration tests, frame length checks,
configuration validation and a verified HTTPS/WSS exchange. The TLS test uses
the OpenSSL CLI to generate temporary credentials and skips if it is absent.

## Protocol walkthrough

- `handshake` validates the HTTP upgrade at / and computes the version 13 accept value.
- `read_frame` reads exact byte counts from the TCP stream, validates flags and
  lengths before allocating the payload, and removes the client mask.
- `MyServer.chat` reassembles fragments, handles ping, pong and close, and passes
  complete text messages to `chat_message`. Binary messages carry one attachment.
  The first four bytes are two unsigned big-endian 16-bit lengths for the
  UTF-8 sender and filename in bytes. The sender, filename (up to 255 bytes)
  and raw file contents follow in that order. File paths are rejected.
- `frame` encodes unmasked server frames. No extensions or subprotocols are negotiated.

Connections time out after five seconds for the handshake or five minutes
waiting for a complete frame. This educational implementation has not been
certified against a full protocol conformance suite.
