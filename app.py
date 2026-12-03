#!/usr/bin/env python3
"""Serve the single-user flight desk on loopback."""

import argparse
import json
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import voice
from desk import Desk
from scenarios import ROOT


class LocalServer(ThreadingHTTPServer):
    # Finish active transcription and database writes before detaching the workspace.
    daemon_threads = False

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(15)
        return connection, address


class Handler(BaseHTTPRequestHandler):
    def capabilities(self, state):
        return {**state, "voice": voice.available(), "storage": self.server.storage}

    def log_message(self, fmt, *args):
        pass

    def respond(self, status, body, mime="application/json", *, filename=None):
        data = (
            json.dumps(body, ensure_ascii=False).encode()
            if mime == "application/json" and filename is None
            else body
        )
        self.send_response(status)
        text_type = mime.startswith("text/") or mime == "application/json"
        self.send_header(
            "Content-Type", mime + ("; charset=utf-8" if text_type else "")
        )
        if filename:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"'
            )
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
        url = urlsplit(self.path)
        path = url.path
        if path == "/api/state":
            return self.respond(200, self.capabilities(self.server.desk.state()))
        if path == "/api/export":
            try:
                params = parse_qs(url.query, max_num_fields=2)
                [job_id], [file_format] = params["id"], params["format"]
                filename, mime, content = self.server.desk.export(job_id, file_format)
            except (KeyError, ValueError) as exc:
                message = (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else "Choose a draft and a file format."
                )
                return self.respond(400, {"error": message})
            return self.respond(200, content, mime, filename=filename)
        routes = {
            "/": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
            "/favicon.svg": ("favicon.svg", "image/svg+xml"),
            "/voice-session.js": ("voice-session.js", "text/javascript"),
            "/voice-processor.js": ("voice-processor.js", "text/javascript"),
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
                    self.rfile.read(size),
                    self.headers.get_content_type(),
                    scratch=self.server.workspace,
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
        return self.respond(200, self.capabilities(state))


def serve(directory, port, writer, storage, should_close=lambda: False):
    desk = Desk(directory, writer)
    server = LocalServer(("127.0.0.1", port), Handler)
    server.desk = desk
    server.storage = storage
    server.workspace = Path(directory)
    server.allowed_hosts = {
        f"{host}:{server.server_port}" for host in ("localhost", "127.0.0.1")
    }
    stop = threading.Event()

    def work():
        while not stop.is_set():
            if should_close():
                stop.set()
                server.shutdown()
                break
            advanced = desk.tick()
            stop.wait(0.08 if advanced else 0.4)

    def terminate(_signum, _frame):
        stop.set()
        # shutdown must run on a different thread from serve_forever.
        threading.Thread(target=server.shutdown, daemon=True).start()

    previous_handler = signal.signal(signal.SIGTERM, terminate)
    worker = threading.Thread(target=work, name="fieldwork-jobs")
    worker.start()
    print(f"Fieldwork is ready at http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        worker.join()
        signal.signal(signal.SIGTERM, previous_handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    location = parser.add_mutually_exclusive_group()
    location.add_argument(
        "--data",
        type=Path,
        help="Open an explicit plaintext workspace (including a legacy workspace).",
    )
    location.add_argument(
        "--encrypted-image",
        type=Path,
        help="Open or create an encrypted macOS workspace sparse bundle.",
    )
    location.add_argument(
        "--managed-lab", type=Path, help="Open an enrolled fictional pilot replica."
    )
    parser.add_argument("--device", help="Device ID in the selected local pilot lab.")
    parser.add_argument(
        "--storage-password-stdin",
        action="store_true",
        help="Read the image passphrase from stdin in place of the macOS Keychain.",
    )
    parser.add_argument("--port", type=int, default=8741)
    parser.add_argument(
        "--writer",
        choices=["auto", "recorded", "local"],
        default="auto",
        help="Auto uses a locally installed follow-up model when available. Recorded works without a model server.",
    )
    args = parser.parse_args()
    from workspace_storage import default_encrypted_image, open_workspace

    if bool(args.device) != bool(args.managed_lab):
        parser.error("Use --managed-lab and --device together.")
    if args.managed_lab and args.storage_password_stdin:
        parser.error("Use --storage-password-stdin with an encrypted workspace.")

    # Upgrades may have a plaintext workspace in this checkout. Keep it discoverable.
    if (
        args.data is None
        and args.encrypted_image is None
        and args.managed_lab is None
        and sys.platform == "darwin"
        and (ROOT / "workspace/desk.sqlite3").exists()
        and not default_encrypted_image().exists()
    ):
        print(
            "Using a new encrypted workspace. Your existing data is available "
            "with --data workspace.",
            file=sys.stderr,
        )

    try:
        if args.managed_lab:
            from managed_devices import open_device

            location = open_device(args.managed_lab, args.device)
        else:
            location = open_workspace(
                plaintext_path=args.data,
                encrypted_image=args.encrypted_image,
                password_stdin=args.storage_password_stdin,
            )
        with location as workspace:
            serve(
                workspace.path,
                args.port,
                args.writer,
                workspace.description,
                workspace.should_close,
            )
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Fieldwork could not open the workspace. {exc}\n")
