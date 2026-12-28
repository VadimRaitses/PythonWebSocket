"""Load shared settings relative to this module, independent of working directory."""
import json
import os
import ssl
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


def load(local=ROOT / "local.json"):
    values = json.loads((ROOT / "defaults.json").read_text(encoding="utf8"))
    if local is not None and local.exists():
        overrides = json.loads(local.read_text(encoding="utf8"))
        if not isinstance(overrides, dict):
            raise ValueError("Expected a JSON object in local.json")
        for key, value in overrides.items():
            if key not in values or type(value) is not type(values[key]):
                raise ValueError(f"Unknown setting or invalid type: {key}")
            values[key] = value
    for key in ("bind_host", "web_host"):
        values[key] = os.environ.get("CHAT_" + key.upper(), values[key])
    for key, value in values.items():
        if type(value) is int and value <= 0:
            raise ValueError(f"{key} must be positive")
        if isinstance(value, list) and not all(isinstance(s, str) and s.strip() for s in value):
            raise ValueError(f"Invalid entries in {key}")
        if not value and type(value) is not bool:
            raise ValueError(f"Empty setting: {key}")
    settings = SimpleNamespace(**values)
    if max(settings.port, settings.web_port) > 65535:
        raise ValueError("Invalid server port")
    url = urlsplit(settings.websocket_url)
    if (url.scheme not in ("ws", "wss") or not url.hostname or url.username is not None
            or url.port == 0 or url.query or url.fragment or not url.path.isascii()
            or any(c.isspace() for c in settings.websocket_url)):
        raise ValueError("Invalid websocket_url")
    if settings.tls_enabled and url.scheme != "wss":
        raise ValueError("Native TLS requires a wss:// websocket_url")
    settings.path = url.path or "/"
    return settings


def server_context(settings):
    if not settings.tls_enabled:
        return None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(ROOT / settings.tls_cert, ROOT / settings.tls_key)
    return context


config = load()
