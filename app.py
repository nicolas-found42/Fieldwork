#!/usr/bin/env python3
"""Serve the single-user flight desk on loopback."""

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import voice
from desk import Desk
from scenarios import ROOT


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def respond(self, status, body, mime="application/json"):
        data = (
            json.dumps(body, ensure_ascii=False).encode()
            if mime == "application/json"
            else body
        )
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        return self.headers.get("Host", "") in self.server.allowed_hosts

    def do_GET(self):
        if not self.valid_host():
            return self.respond(403, {"error": "Local access only."})
        path = urlsplit(self.path).path
        if path == "/api/state":
            return self.respond(
                200, {**self.server.desk.state(), "voice": voice.available()}
            )
        routes = {
            "/": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
            "/favicon.svg": ("favicon.svg", "image/svg+xml"),
        }
        if path in routes:
            file, mime = routes[path]
            return self.respond(200, (ROOT / "public" / file).read_bytes(), mime)
        return self.respond(404, {"error": "Page not found."})

    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin") not in (
            None,
            "http://" + self.headers.get("Host", ""),
        ):
            return self.respond(403, {"error": "Local access only."})
        if self.path == "/api/transcribe":
            try:
                if not self.server.desk.state()["session"]:
                    raise ValueError("Start a local session first.")
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8_000_000:
                    raise ValueError("Recording is too large or empty.")
                transcript = voice.transcribe(
                    self.rfile.read(size), self.headers.get_content_type()
                )
                return self.respond(200, {"text": transcript})
            except ValueError as exc:
                return self.respond(400, {"error": str(exc)})
        if (
            self.path != "/api/action"
            or self.headers.get_content_type() != "application/json"
        ):
            return self.respond(400, {"error": "Use a JSON action."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 100000:
                raise ValueError("Invalid request size.")
            args = json.loads(self.rfile.read(size))
            if not isinstance(args, dict):
                raise TypeError("Expected an action.")
            state = self.server.desk.action(args["action"], args)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return self.respond(400, {"error": str(exc)})
        return self.respond(200, {**state, "voice": voice.available()})


def serve(directory, port, writer):
    desk = Desk(directory, writer)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.desk = desk
    server.allowed_hosts = {
        f"{host}:{server.server_port}" for host in ("localhost", "127.0.0.1")
    }
    stop = threading.Event()

    def work():
        while not stop.is_set():
            advanced = desk.tick()
            stop.wait(0.08 if advanced else 0.4)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    print(f"Fieldwork is ready at http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        worker.join(50)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "workspace")
    parser.add_argument("--port", type=int, default=8741)
    parser.add_argument(
        "--writer",
        choices=["recorded", "local"],
        default="recorded",
        help="Replay drafts produced by local Qwen, or run installed qwen3:0.6b via local Ollama.",
    )
    args = parser.parse_args()
    serve(args.data, args.port, args.writer)
