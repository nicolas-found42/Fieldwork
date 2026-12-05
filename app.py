#!/usr/bin/env python3
"""Serve the local Fieldwork workspace on loopback."""

import argparse
import json
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

import voice
from desk import Desk, event, get, put
from scenarios import ROOT
from state_delta import WorkspaceRevision
from workflow_files import MAX_FILE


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

    def respond(
        self, status, body, mime="application/json", *, filename=None, etag=None
    ):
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
        if etag:
            self.send_header("ETag", etag)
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

    def compact_view(self, url):
        return url.query == "view=desktop" and self.server.desk.mode == "workspace"

    def do_GET(self):
        if not self.valid_host():
            return self.respond(403, {"error": "Local access only."})
        url = urlsplit(self.path)
        path = url.path
        if path.startswith("/connection/callback/"):
            connections = self.server.desk.connections
            if not connections:
                return self.respond(
                    404, {"error": "Open a workspace connection first."}
                )
            source = unquote(path.removeprefix("/connection/callback/"))
            redirect = "http://" + self.headers["Host"] + path
            try:
                params = parse_qs(url.query, max_num_fields=20)
                if "error" in params:
                    raise ValueError(
                        "Authorization was declined. Return to Connections to try again."
                    )
                connections.complete_authorization(
                    source, redirect, params["code"][0], params["state"][0]
                )
                with self.server.desk.lock:
                    self.server.desk.request_sync()
            except (KeyError, ValueError, OSError):
                return self.respond(
                    400,
                    {
                        "error": "Authorization did not finish. Return to Connections and try again."
                    },
                )
            self.send_response(303)
            self.send_header("Location", "/#connections")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            return
        if path == "/api/state":
            capability = voice.available()
            compact = self.compact_view(url)
            validator = self.server.revision.current(
                voice_available=capability, compact=compact
            )
            if validator and self.headers.get("If-None-Match") == validator:
                self.send_response(304)
                self.send_header("ETag", validator)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return None
            state = self.server.desk.state(compact=compact)
            state.update(voice=capability, storage=self.server.storage)
            # A concurrent change invalidates this pre-read stamp on the next poll.
            return self.respond(200, state, etag=validator)
        if path == "/api/models" and self.server.desk.mode == "workspace":
            from local_writer import model_status

            desk = self.server.desk
            return self.respond(
                200,
                model_status(
                    desk.harness.roles,
                    desk.harness.config.get("model_digests", {}),
                    getattr(desk.vault.embeddings, "model", None),
                ),
            )
        if path in {
            "/api/decisions", "/api/meetings", "/api/knowledge", "/api/experiments",
            "/api/projects", "/api/practice", "/api/paperwork", "/api/travel", "/api/studio", "/api/journal", "/api/topic-chat",
            "/api/ideas", "/api/collaborators",
        }:
            try:
                versioned = path in {"/api/experiments", "/api/paperwork", "/api/travel", "/api/ideas", "/api/collaborators"}
                params = parse_qs(url.query, max_num_fields=3 if versioned else 2)
                [identity] = params.get("id", [""])
                [query] = params.get("query", [""])
                if len(identity) > 128 or len(query) > 160:
                    raise ValueError("This search is too long.")
                load = {
                    "/api/decisions": self.server.desk.decision_records,
                    "/api/meetings": self.server.desk.meeting_records,
                    "/api/knowledge": self.server.desk.knowledge_records,
                    "/api/experiments": self.server.desk.experiment_records,
                    "/api/projects": self.server.desk.project_records,
                    "/api/practice": self.server.desk.practice_records,
                    "/api/paperwork": self.server.desk.paperwork_records,
                    "/api/travel": self.server.desk.travel_records,
                    "/api/studio": self.server.desk.studio_records,
                    "/api/journal": self.server.desk.journal_records,
                    "/api/topic-chat": self.server.desk.chat_records,
                    "/api/ideas": self.server.desk.idea_records,
                    "/api/collaborators": self.server.desk.collaborator_records,
                }[path]
                if versioned and "revision" in params:
                    [revision] = params["revision"]
                    if not identity or len(revision) > 10:
                        raise ValueError("Choose a saved record revision.")
                    result = load(identity, query.strip(), revision=int(revision))
                else:
                    result = load(identity, query.strip())
            except ValueError as exc:
                return self.respond(400, {"error": str(exc) or "Choose a workspace record."})
            return self.respond(200, result)
        if path in {"/api/paperwork-export", "/api/travel-export"}:
            try:
                params = parse_qs(url.query, max_num_fields=3)
                [identity], [revision] = params.get("id", []), params.get("revision", [])
                [attachment] = params.get("attachment", [""])
                if len(identity) != 32 or len(revision) > 10 or len(attachment) > 128:
                    raise ValueError("Choose a saved workspace revision.")
                export = self.server.desk.travel_export if path == "/api/travel-export" else self.server.desk.paperwork_export
                data, filename, mime = export(identity, int(revision), attachment)
            except ValueError as exc:
                return self.respond(400, {"error": str(exc) or "Choose a saved workspace revision."})
            return self.respond(200, data, mime, filename=filename)
        if path in {"/api/studio-export", "/api/journal-export", "/api/topic-chat-export", "/api/idea-export"}:
            try:
                params = parse_qs(url.query, max_num_fields=2)
                [identity], [revision] = params.get("id", []), params.get("revision", [])
                if len(identity) != 32 or len(revision) > 10:
                    raise ValueError("Choose a saved workspace revision.")
                export, filename = {
                    "/api/studio-export": (self.server.desk.studio_export, "story.md"),
                    "/api/journal-export": (self.server.desk.journal_export, "journal.md"),
                    "/api/topic-chat-export": (self.server.desk.chat_export, "conversation.md"),
                    "/api/idea-export": (self.server.desk.idea_export, "concept.md"),
                }[path]
                data = export(identity, int(revision))
            except ValueError as exc:
                return self.respond(400, {"error": str(exc) or "Choose a saved workspace revision."})
            return self.respond(200, data, "text/markdown", filename=filename)
        if path == "/api/experiment-export":
            try:
                params = parse_qs(url.query, max_num_fields=2)
                [identity], [revision] = params["id"], params["revision"]
                if len(identity) > 32 or len(revision) > 10:
                    raise ValueError("Choose a saved experiment assessment.")
                result = self.server.desk.experiment_records(identity, revision=int(revision))
                if not result.get("reviewed"):
                    raise ValueError("Review the assessment before exporting it.")
            except (KeyError, ValueError) as exc:
                message = str(exc) if isinstance(exc, ValueError) else "Choose a saved experiment assessment."
                return self.respond(400, {"error": message or "Choose a saved experiment assessment."})
            content = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
            return self.respond(200, content, "application/json", filename="experiment.json")
        if path == "/api/today":
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

            try:
                params = parse_qs(url.query, max_num_fields=1)
                [timezone] = params.get("timezone", ["UTC"])
                if len(timezone) > 100:
                    raise ValueError("Timezone is too long.")
                result = self.server.desk.attention(ZoneInfo(timezone))
            except (ValueError, ZoneInfoNotFoundError):
                return self.respond(400, {"error": "Choose a valid timezone."})
            return self.respond(200, result)
        if path in ("/api/data-lab", "/api/data-lab-export"):
            try:
                params = parse_qs(url.query, max_num_fields=3)
                [identity] = params.get("id", [""])
                [query] = params.get("query", [""])
                if len(identity) > 32 or len(query) > 160:
                    raise ValueError("This analysis search is too long.")
                if path == "/api/data-lab-export":
                    from data_lab import export

                    [revision], [kind] = params["revision"], params["format"]
                    if not identity or len(revision) > 10:
                        raise ValueError("Select a saved analysis version before exporting.")
                    result = self.server.desk.analysis_records(identity, revision=int(revision))
                    filename, mime, content = export(result, kind)
                    return self.respond(200, content, mime, filename=filename)
                result = self.server.desk.analysis_records(identity, query.strip())
            except (KeyError, ValueError) as exc:
                message = str(exc) if isinstance(exc, ValueError) else "Choose an analysis and a download format."
                return self.respond(400, {"error": message or "Choose a saved analysis."})
            return self.respond(200, result)
        if self.server.desk.mode == "workspace" and path in {
            "/api/job",
            "/api/trace",
            "/api/inference",
            "/api/note",
            "/api/delivery",
            "/api/edit",
        }:
            return self.inspection(path, url.query)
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
            "/decisions.js": ("decisions.js", "text/javascript"),
            "/today.js": ("today.js", "text/javascript"),
            "/data-lab.js": ("data-lab.js", "text/javascript"),
            "/meetings.js": ("meetings.js", "text/javascript"),
            "/knowledge.js": ("knowledge.js", "text/javascript"),
            "/experiments.js": ("experiments.js", "text/javascript"),
            "/projects.js": ("projects.js", "text/javascript"),
            "/practice.js": ("practice.js", "text/javascript"),
            "/paperwork.js": ("paperwork.js", "text/javascript"),
            "/travel.js": ("travel.js", "text/javascript"),
            "/studio.js": ("studio.js", "text/javascript"),
            "/journal.js": ("journal.js", "text/javascript"),
            "/topic-chat.js": ("topic-chat.js", "text/javascript"),
            "/ideas.js": ("ideas.js", "text/javascript"),
            "/collaborators.js": ("collaborators.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
            "/startup.js": ("startup.js", "text/javascript"),
            "/favicon.svg": ("favicon.svg", "image/svg+xml"),
            "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
            "/survey.js": ("survey.js", "text/javascript"),
            "/fonts/newsreader.woff2": ("fonts/newsreader.woff2", "font/woff2"),
            "/fonts/figtree.woff2": ("fonts/figtree.woff2", "font/woff2"),
            "/fonts/lucide.woff2": ("fonts/lucide.woff2", "font/woff2"),
            "/voice-session.js": ("voice-session.js", "text/javascript"),
            "/voice-processor.js": ("voice-processor.js", "text/javascript"),
        }
        if path in routes:
            file, mime = routes[path]
            return self.respond(200, (ROOT / "public" / file).read_bytes(), mime)
        return self.respond(404, {"error": "Page not found."})

    def inspection(self, path, query):
        desk = self.server.desk
        try:
            params = parse_qs(query, max_num_fields=2)
            [identity] = params["id"]
            if len(identity) > 2048:
                raise ValueError("The inspection identifier is too long.")
            if path == "/api/delivery":
                [destination] = params["destination"]
                result = desk.inspect_delivery(identity, destination)
            elif path == "/api/inference":
                [call] = params["call"]
                result = desk.inspect_inference(identity, call)
            elif path in {"/api/job", "/api/trace"}:
                result = desk.inspect_job(identity, trace=path == "/api/trace")
            elif path == "/api/note":
                result = desk.inspect_note(identity)
            else:
                result = desk.inspect_edit(identity)
        except (KeyError, ValueError) as exc:
            message = (
                str(exc)
                if isinstance(exc, ValueError)
                else "Choose an item to inspect."
            )
            return self.respond(404, {"error": message})
        return self.respond(200, result)

    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin") not in (
            None,
            "http://" + self.headers.get("Host", ""),
        ):
            return self.respond(403, {"error": "Local access only."})
        parsed = urlsplit(self.path)
        if parsed.path in {"/api/paperwork-attachment", "/api/travel-attachment"}:
            try:
                params = parse_qs(parsed.query, max_num_fields=3)
                [identity], [revision], [name] = (
                    params.get("id", []), params.get("revision", []), params.get("name", []),
                )
                size = int(self.headers.get("Content-Length", "0"))
                if (
                    len(identity) != 32 or len(revision) > 10 or len(name) > 160
                    or not 0 < size <= MAX_FILE or self.headers.get_content_type() != "application/octet-stream"
                ):
                    raise ValueError("Choose a file of at most 8 MB for a saved record.")
                content = self.rfile.read(size)
                if len(content) != size:
                    raise ValueError("The upload ended early. Choose the file again.")
                attach = self.server.desk.attach_travel if parsed.path == "/api/travel-attachment" else self.server.desk.attach_paperwork
                result = attach(identity, int(revision), name, content)
                return self.respond(200, result)
            except (ValueError, OSError) as exc:
                return self.respond(400, {"error": str(exc) or "Choose a file to attach."})
        if parsed.path == "/api/transcribe":
            try:
                if parsed.query:
                    params = parse_qs(parsed.query, max_num_fields=2)
                    context = next((key for key in ("exercise", "story") if key in params), "")
                    [identity], [revision] = params.get(context, []), params.get("revision", [])
                    if len(identity) != 32 or not identity.isalnum() or not 0 < len(revision) <= 10:
                        raise ValueError("Choose a saved workspace version before recording.")
                    check = self.server.desk.practice_transcription if context == "exercise" else self.server.desk.studio_transcription
                    check(identity, int(revision))
                else:
                    with self.server.desk.tx() as db:
                        session = get(db, "session")
                    if not session:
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
            parsed.path not in {"/api/action", "/api/data-lab"}
            or self.headers.get_content_type() != "application/json"
        ):
            return self.respond(400, {"error": "Use a JSON action."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            limit = 1_600_000 if parsed.path == "/api/data-lab" else 100_000
            if not 0 < size <= limit:
                raise ValueError("Invalid request size.")
            args = json.loads(self.rfile.read(size))
            if not isinstance(args, dict):
                raise TypeError("Expected an action.")
            if parsed.path == "/api/data-lab":
                return self.respond(200, self.server.desk.analysis_action(args))
            compact = self.compact_view(parsed)
            if args["action"] in ("save_decision", "draft_decision"):
                result = self.server.desk.decision_action(args)
                return self.respond(200, result)
            if args["action"] in {
                "save_meeting", "draft_meeting_prep", "draft_meeting_recap",
                "draft_meeting_email", "draft_meeting_tasks",
            }:
                result = self.server.desk.meeting_action(args)
                return self.respond(200, result)
            if args["action"] in {"ask_knowledge", "designate_knowledge_policy", "draft_handbook"}:
                result = self.server.desk.knowledge_action(args)
                return self.respond(200, result)
            if args["action"] in {"save_project", "draft_project_update"}:
                return self.respond(200, self.server.desk.project_action(args))
            if args["action"] in {"preview_practice", "save_practice", "assess_practice"}:
                return self.respond(200, self.server.desk.practice_action(args))
            if args["action"] in {"save_paperwork", "review_paperwork", "remove_paperwork_attachment"}:
                return self.respond(200, self.server.desk.paperwork_action(args))
            if args["action"] in {"save_trip", "attach_trip_source", "add_trip_entry", "remove_trip_source", "check_trip", "prepare_trip"}:
                return self.respond(200, self.server.desk.travel_action(args))
            if args["action"] in {
                "save_story", "add_scene", "save_story_fact", "set_story_canon", "rename_scene",
                "move_scene", "fork_scene", "save_scene_branch", "choose_scene_branch",
                "review_scene", "review_scene_model", "dismiss_continuity", "generate_scene",
            }:
                return self.respond(200, self.server.desk.studio_action(args))
            if args["action"] in {
                "preview_journal", "save_journal", "refresh_journal", "suggest_journal_themes",
                "approve_journal_theme", "share_journal", "review_journal",
            }:
                return self.respond(200, self.server.desk.journal_action(args))
            if args["action"] in {
                "save_topic_chat", "refresh_topic_chat", "pin_topic_chat",
                "remove_topic_chat_pin", "send_topic_chat", "review_topic_chat",
            }:
                return self.respond(200, self.server.desk.chat_action(args))
            if args["action"] in {
                "save_idea", "confirm_idea_link", "propose_idea_options", "generate_idea_options",
                "save_idea_concept", "choose_idea_concept", "review_idea", "recapture_idea_sources",
                "queue_idea_brief",
            }:
                return self.respond(200, self.server.desk.idea_action(args))
            if args["action"] in {"find_collaborators", "save_collaborator", "merge_collaborators", "split_collaborator"}:
                return self.respond(200, self.server.desk.collaborator_action(args))
            if args["action"] in {
                "save_experiment_plan", "save_experiment_observation", "remove_experiment_observation",
                "save_experiment_assessment", "review_experiment",
            }:
                result = self.server.desk.experiment_action(args)
                return self.respond(200, result)
            if args["action"] == "connect_source" and self.server.desk.connections:
                source = args["source"]
                redirect = (
                    "http://"
                    + self.headers["Host"]
                    + "/connection/callback/"
                    + quote(source, safe="")
                )
                url = self.server.desk.connections.authorization_url(source, redirect)
                state = {**self.server.desk.state(compact=compact), "oauth_url": url}
            else:
                state = self.server.desk.action(args["action"], args, compact=compact)
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            return self.respond(400, {"error": str(exc)})
        return self.respond(200, self.capabilities(state))


def network_route_available():
    """Read the operating system route without sending a connectivity probe."""
    if sys.platform == "darwin":
        try:
            result = subprocess.run(
                ["/usr/sbin/scutil", "--nwi"],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
            return any(
                line.strip().startswith("Network interfaces:")
                and bool(line.split(":", 1)[1].strip())
                for line in result.stdout.splitlines()
            )
        except (OSError, subprocess.SubprocessError):
            return False
    routes = Path("/proc/net/route")
    if routes.is_file():
        for line in routes.read_text().splitlines()[1:]:
            fields = line.split()
            if (
                len(fields) > 3
                and fields[0] != "lo"
                and fields[1] == "00000000"
                and int(fields[3], 16) & 1
            ):
                return True
        ipv6 = Path("/proc/net/ipv6_route")
        return ipv6.is_file() and any(
            fields[0] == "0" * 32 and fields[1] == "00" and fields[-1] != "lo"
            for line in ipv6.read_text().splitlines()
            if len(fields := line.split()) >= 10
        )
    return False


def serve(
    directory,
    port,
    writer,
    storage,
    should_close=lambda: False,
    *,
    managed_policy=None,
):
    desk = Desk(directory, writer, mode="workspace", managed_policy=managed_policy)
    server = LocalServer(("127.0.0.1", port), Handler)
    server.desk = desk
    server.revision = WorkspaceRevision(desk)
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

    def synchronize():
        while not stop.is_set():
            try:
                desk.sync_workspace(network_route_available())
            except (ValueError, RuntimeError, OSError) as exc:
                with desk.tx(write=True) as db:
                    detail = str(exc)[:300]
                    if get(db, "sync_error") != detail:
                        put(db, "sync_error", detail)
                        event(db, "Sync needs attention", detail)
                    desk.syncing = False
            stop.wait(2)

    def terminate(_signum, _frame):
        stop.set()
        # shutdown must run on a different thread from serve_forever.
        threading.Thread(target=server.shutdown, daemon=True).start()

    previous_handler = signal.signal(signal.SIGTERM, terminate)
    worker = threading.Thread(target=work, name="fieldwork-jobs")
    sync_worker = (
        threading.Thread(target=synchronize, name="fieldwork-sync")
        if desk.connections
        else None
    )
    if sync_worker:
        sync_worker.start()
    worker.start()
    print(f"Fieldwork is ready at http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        server.revision.close()
        worker.join()
        if sync_worker:
            sync_worker.join()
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
        "--managed-profile", type=Path, help="Open an administrator-enrolled workspace."
    )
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
        help="Auto uses the installed local Gemma model. Recorded works without a model server.",
    )
    args = parser.parse_args()
    from workspace_storage import default_encrypted_image, open_workspace

    if args.managed_profile and args.storage_password_stdin:
        parser.error("Use --storage-password-stdin with an encrypted workspace.")

    # Upgrades may have a plaintext workspace in this checkout. Keep it discoverable.
    if (
        args.data is None
        and args.encrypted_image is None
        and args.managed_profile is None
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
        if args.managed_profile:
            from managed_workspace import open_managed_workspace

            location = open_managed_workspace(args.managed_profile)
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
                managed_policy=getattr(workspace, "policy", None),
            )
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Fieldwork could not open the workspace. {exc}\n")
