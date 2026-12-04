"""Configuration and credentials for account sources on a Fieldwork laptop."""

import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from cloud_http import ProviderError, ProviderHTTP
from workspace_keychain import WorkspaceKeychain

GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_CREDENTIALS = "https://console.developers.google.com/auth/clients"
GOOGLE_SCOPE = "https://www.googleapis.com/auth/"
DRAGON_URL = "https://taming-the-dragon.web.app/mcp"
LOCAL_SOURCE = "Local folders"
SERVICE = b"com.found42.fieldwork.cloud"
_CONFIG_LOCK = threading.RLock()


def field(name, label, kind="text", placeholder=None):
    result = {"name": name, "label": label, "type": kind}
    if placeholder:
        result["placeholder"] = placeholder
    return result


TOKEN = field("token", "Access token", "password")
CLIENT = (
    field("client_id", "Google OAuth desktop client ID"),
    field("client_secret", "Google OAuth desktop client secret", "password"),
)
DRAGON_EXPORT_FIELDS = (
    field(
        "export_path",
        "Dragon export file",
        placeholder="Optional absolute path to the downloaded JSON file",
    ),
    field(
        "export_confirmation",
        "This export came from the Dragon workspace linked here",
        "checkbox",
    ),
)
DEFINITIONS = {
    "gmail": ("Gmail", GOOGLE_CREDENTIALS, CLIENT, True),
    "calendar": (
        "Google Calendar",
        GOOGLE_CREDENTIALS,
        CLIENT
        + (
            field(
                "calendar_ids",
                "Calendar IDs",
                placeholder="All accessible calendars by default",
            ),
        ),
        False,
    ),
    "drive": (
        "Google Drive",
        GOOGLE_CREDENTIALS,
        (
            field(
                "source_folder_ids", "Folders to sync", "textarea",
                "Paste one Google Drive folder link or ID per line",
            ),
        ) + CLIENT + (field("folder_id", "Destination folder ID", placeholder="Optional"),),
        True,
    ),
    "hubspot": (
        "HubSpot",
        "https://app.hubspot.com/",
        (
            field(
                "portal_id",
                "HubSpot portal ID",
                placeholder="Optional, for record links",
            ),
        ),
        True,
    ),
    "notion": (
        "Notion",
        "https://app.notion.com/developers/connections",
        (
            field(
                "page_id",
                "Destination page ID",
                placeholder="Required to publish new pages",
            ),
        ),
        True,
    ),
    "asana": (
        "Asana",
        "https://app.asana.com/0/my-apps",
        (
            field(
                "workspace_id",
                "Workspace ID",
                placeholder="All accessible workspaces by default",
            ),
            field(
                "project_ids",
                "Project IDs to sync",
                placeholder="All accessible projects by default",
            ),
            field("project_id", "Destination project ID", placeholder="Optional"),
        ),
        True,
    ),
    "slack": (
        "Slack",
        "https://api.slack.com/apps?new_app=1",
        (
            field(
                "channel_ids",
                "Channel IDs",
                placeholder="All visible conversations by default",
            ),
        ),
        False,
    ),
    "transcripts": (
        "Meeting transcripts",
        "https://app.fireflies.ai/integrations/custom/fireflies",
        (),
        False,
    ),
    "dragon": (
        "Taming the Dragon",
        "https://taming-the-dragon.web.app/",
        (
            field("base_url", "Dragon MCP endpoint", "url", placeholder=DRAGON_URL),
            field("category", "Destination category", placeholder="Optional"),
        ),
        True,
    ),
}
READ_SCOPES = {
    "gmail": ("gmail.readonly",),
    "calendar": ("calendar.readonly",),
    "drive": ("drive.readonly",),
}
WRITE_SCOPES = {"gmail": "gmail.compose", "drive": "drive.file"}
# Where each connector's credential comes from: a setup hint plus direct links
# to the provider pages that issue keys or host the sign-in step.
SETUP = {
    "gmail": {
        "hint": (
            "Enable the Gmail API, configure the consent screen, and add "
            "yourself as a test user. Create a Desktop app OAuth client, save "
            "its ID and secret here, then choose Authorize to sign in with "
            "Google. Testing-mode approvals expire after 7 days."
        ),
        "links": (
            ("Enable the Gmail API", "https://console.cloud.google.com/apis/enableflow;apiid=gmail.googleapis.com"),
            ("Create an OAuth client", GOOGLE_CREDENTIALS),
            ("Add a test user", "https://console.developers.google.com/auth/audience"),
        ),
    },
    "calendar": {
        "hint": (
            "Enable the Google Calendar API, configure the consent screen, "
            "and add yourself as a test user. Create a Desktop app OAuth "
            "client, save its ID and secret here, then choose Authorize to "
            "sign in with Google."
        ),
        "links": (
            ("Enable the Calendar API", "https://console.cloud.google.com/flows/enableapi?apiid=calendar-json.googleapis.com"),
            ("Create an OAuth client", GOOGLE_CREDENTIALS),
            ("Add a test user", "https://console.developers.google.com/auth/audience"),
        ),
    },
    "drive": {
        "hint": (
            "Enable the Google Drive API, configure the consent screen, and "
            "add yourself as a test user. Create a Desktop app OAuth client, "
            "save its ID and secret here, then choose Authorize to sign in "
            "with Google."
        ),
        "links": (
            ("Enable the Drive API", "https://console.cloud.google.com/flows/enableapi?apiid=drive.googleapis.com"),
            ("Create an OAuth client", GOOGLE_CREDENTIALS),
            ("Add a test user", "https://console.developers.google.com/auth/audience"),
        ),
    },
    "hubspot": {
        "hint": (
            "HubSpot retired legacy private app creation. Create a service "
            "key under Settings > Integrations > Service keys and copy it. "
            "An existing private app token still works."
        ),
        "links": (
            ("Service key guide", "https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/account-service-keys"),
            ("Open HubSpot settings", "https://app.hubspot.com/"),
        ),
    },
    "notion": {
        "hint": (
            "Create an internal connection in Notion's developer portal, copy "
            "its API token, and share the pages you want imported through "
            "Content access or the page's Connections menu."
        ),
        "links": (
            ("Create a connection", "https://app.notion.com/developers/connections"),
            ("Internal connection guide", "https://developers.notion.com/guides/connections-and-tokens/internal-connections"),
        ),
    },
    "asana": {
        "hint": (
            "Create a personal access token in Asana for an account that can "
            "read the workspaces you want to sync."
        ),
        "links": (
            ("Create a personal access token", "https://app.asana.com/0/my-apps"),
            ("Token guide", "https://developers.asana.com/docs/personal-access-token"),
        ),
    },
    "slack": {
        "hint": (
            "Create a Slack app, add the conversation read and history "
            "scopes, and install it to your workspace. Paste the user OAuth "
            "token (xoxp-) to include private channels and DMs; a bot token "
            "(xoxb-) only reads conversations the app was invited to."
        ),
        "links": (
            ("Create a Slack app", "https://api.slack.com/apps?new_app=1"),
            ("History method scopes", "https://docs.slack.dev/reference/methods/conversations.history/"),
        ),
    },
    "transcripts": {
        "hint": (
            "Copy the Fireflies API key from Integrations > Fireflies API (or "
            "Settings > Developer settings). The free plan works with rate "
            "limits; sharing decides which transcripts it can read."
        ),
        "links": (
            ("Copy your Fireflies API key", "https://app.fireflies.ai/integrations/custom/fireflies"),
            ("API authentication", "https://docs.fireflies.ai/fundamentals/authorization"),
        ),
    },
    "dragon": {
        "hint": (
            "Sign in to Dragon and open Account > Connections > MCP "
            "connections > Manage. Choose Read only for sync or Read and "
            "write for approved task delivery, then create the connection; "
            "the token is shown once."
        ),
        "links": (("Create a Dragon token", "https://taming-the-dragon.web.app/"),),
    },
}


def connection_key(source):
    if not isinstance(source, str):
        raise ValueError("Choose a cloud source.")  # noqa: TRY004 - public validation error
    picked = source.strip().casefold()
    if picked in DEFINITIONS:
        return picked
    for key, (name, *_rest) in DEFINITIONS.items():
        if picked == name.casefold():
            return key
    if picked in ("folders", LOCAL_SOURCE.casefold()):
        return "folders"
    raise ValueError("Choose a cloud source.")


def _configs(value):
    if isinstance(value, dict) and isinstance(value.get("sources"), dict):
        return value
    raise ValueError("The connection settings file could not be read.")


def _callback(callback_url):
    parsed = urlsplit(callback_url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
        or parsed.username
        or parsed.password
        or not parsed.port
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("OAuth must return to this app's loopback address.")
    return callback_url


def drive_folder_ids(value):
    if not isinstance(value, str) or len(value) > 8192:
        raise ValueError("Enter Google Drive folder links or IDs.")
    folders = set()
    for part in re.split(r"[\s,]+", value):
        if not part:
            continue
        if "://" in part:
            url = urlsplit(part)
            match = re.fullmatch(r"/drive/(?:u/\d+/)?folders/([\w-]+)/?", url.path)
            part = match.group(1) if match and url.netloc == "drive.google.com" and url.scheme == "https" else ""
        if not re.fullmatch(r"[A-Za-z0-9_-]+", part) or part == "root":
            raise ValueError("Enter a specific Google Drive folder link or ID on each line.")
        folders.add(part)
    return "\n".join(sorted(folders))


class CloudConnections:
    def __init__(self, directory, *, http=None, keychain=None):
        self.path = Path(directory) / "cloud-connections.json"
        self.http = http or ProviderHTTP()
        self._keychain = keychain
        self._pending_auth = {}
        self._refresh_locks = {key: threading.Lock() for key in READ_SCOPES}

    def _load(self):
        try:
            return _configs(json.loads(self.path.read_text()))
        except FileNotFoundError:
            return {"sources": {}}
        except (OSError, TypeError, json.JSONDecodeError):
            raise ValueError(
                "The connection settings file could not be read."
            ) from None

    def _write(self, config):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(config, stream, sort_keys=True, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _secret_key(self, config, source, slot):
        if not config.get("keychain_id"):
            config["keychain_id"] = secrets.token_hex(16)
        return f"{config['keychain_id']}:{source}:{slot}".encode()

    def _credentials(self):
        if self._keychain is None:
            try:
                self._keychain = WorkspaceKeychain(service=SERVICE)
            except OSError:
                raise ValueError(
                    "Provider credentials require macOS Keychain."
                ) from None
        return self._keychain

    def _secret(self, config, source):
        slot = config["sources"].get(source, {}).get("credential_slot")
        if not config.get("keychain_id") or not slot:
            return {}
        value = self._credentials().get(self._secret_key(config, source, slot))
        try:
            result = json.loads(value) if value else {}
        except (TypeError, ValueError):
            raise ValueError("This connector's saved credential is invalid.") from None
        if not isinstance(result, dict):
            raise ValueError("This connector's saved credential is invalid.")  # noqa: TRY004
        return result

    def _save_secret(self, config, key, secret):
        account = self._secret_key(
            config, key, config["sources"][key]["credential_slot"]
        )
        self._credentials().set(account, json.dumps(secret).encode())

    def _commit_credential(self, config, existing, key, secret):
        """Stage a new Keychain slot before publishing its account identity."""
        current = config["sources"][key]
        previous = existing["sources"].get(key, {}).get("credential_slot")
        slot = secrets.token_hex(16)
        current["credential_slot"] = slot
        self._secret_key(config, key, slot)
        tracked = config.setdefault("keychain_slots", {})
        slots = set(tracked.get(key, []))
        slots.add(slot)
        tracked[key] = sorted(slots)
        rollback = {
            **existing,
            "keychain_id": config["keychain_id"],
            "keychain_slots": tracked,
        }
        self._write(rollback)
        self._save_secret(config, key, secret)
        self._write(config)
        retiring = slots - {slot}
        if previous:
            retiring.add(previous)
        if retiring:
            self._retire_slots(config, key, retiring)

    def _retire_slots(self, config, key, slots):
        for slot in sorted(slots):
            self._credentials().delete(self._secret_key(config, key, slot))
        tracked = config.get("keychain_slots", {})
        remaining = sorted(set(tracked.get(key, [])) - set(slots))
        if remaining:
            tracked[key] = remaining
        else:
            tracked.pop(key, None)
        self._write(config)

    @staticmethod
    def _public(key, settings):
        if key == "folders":
            paths = list(settings.get("paths", []))
            return {
                "key": key,
                "name": LOCAL_SOURCE,
                "paths": paths,
                "fields": [
                    field(
                        "paths",
                        "Folder paths",
                        "text",
                        "Separate absolute paths with commas.",
                    )
                ],
                "status": "connected"
                if paths
                else ("setup required" if settings else "disconnected"),
                "configured": bool(settings),
                "oauth": False,
                "setup_url": "",
                "setup_links": [],
                "setup_hint": "",
                "supports_write": False,
                "supports_send": False,
                "allow_write": False,
                "allow_send": False,
            }
        name, setup_url, fields, writable = DEFINITIONS[key]
        setup = SETUP.get(key, {})
        result = {
            "name": name,
            "key": key,
            "setup_url": setup_url,
            "setup_links": [list(link) for link in setup.get("links", ())],
            "setup_hint": setup.get("hint", ""),
            "oauth": key in READ_SCOPES,
            "fields": [TOKEN, *fields],
            "configured": bool(settings),
            "status": "connected"
            if settings.get("credential")
            else ("setup required" if settings else "disconnected"),
            "allow_write": False,
            "allow_send": False,
            "supports_write": writable,
            "supports_send": key == "gmail",
            "account_label": "",
            "connection_id": "",
        }
        visible_fields = {
            "account_label",
            "connection_id",
            "allow_write",
            "allow_send",
            *(item["name"] for item in fields if item["type"] != "password"),
        }
        result.update(
            {
                field: value
                for field, value in settings.items()
                if field in visible_fields
            }
        )
        if key == "dragon":
            result["base_url"] = result.get("base_url") or DRAGON_URL
            if result["status"] == "connected":
                result["fields"].extend(DRAGON_EXPORT_FIELDS)
                selected = settings.get("workspace_export", {})
                if selected.get("epoch") == result["connection_id"]:
                    result["export_path"] = selected["path"]
        return result

    def list(self):
        with _CONFIG_LOCK:
            sources = self._load()["sources"]
            return [
                self._public(key, sources.get(key, {}))
                for key in (*DEFINITIONS, "folders")
            ]

    def options(self, source):
        key = connection_key(source)
        with _CONFIG_LOCK:
            return self._public(key, self._load()["sources"].get(key, {}))

    def dragon_export(self):
        with _CONFIG_LOCK:
            settings = self._load()["sources"].get("dragon", {})
            selected = settings.get("workspace_export", {})
            if settings.get("credential") and settings.get(
                "connection_id"
            ) == selected.get("epoch"):
                return dict(selected)
            return {}

    def configure(self, source, options=None):
        key = connection_key(source)
        if options is None:
            options = {}
        if not isinstance(options, dict):
            raise ValueError("Enter valid connection settings.")  # noqa: TRY004
        with _CONFIG_LOCK:
            config = self._load()
            existing = {**config, "sources": dict(config["sources"])}
            settings = dict(config["sources"].get(key, {}))
            if key == "folders":
                configured = options.get("paths", settings.get("paths", []))
                if isinstance(configured, str):
                    configured = configured.replace("\n", ",").split(",")
                if not isinstance(configured, list):
                    raise ValueError("Provide one or more local folder paths.")
                paths = list(
                    dict.fromkeys(
                        str(Path(value).expanduser().resolve())
                        for path in configured
                        if (value := _text_option(path, 4096))
                    )
                )
                if any(
                    not Path(path).expanduser().is_absolute()
                    for path in configured
                    if path.strip()
                ):
                    raise ValueError("Enter absolute local folder paths.")
                settings["paths"] = paths
                config["sources"][key] = settings
                self._write(config)
                return self._public(key, settings)
            text_fields = {
                "account_label",
                *(item["name"] for item in DEFINITIONS[key][2]),
            }
            text_fields -= {"client_secret"}
            secret = None
            for name in set(options) & text_fields:
                value = drive_folder_ids(options[name]) if name == "source_folder_ids" else _text_option(options[name], 1024)
                if name == "base_url" and value and value != DRAGON_URL:
                    # A custom Dragon deployment must be explicitly named in the setup.
                    _https_endpoint(value)
                if name == "base_url" and (settings.get(name) or DRAGON_URL) != (
                    value or DRAGON_URL
                ):
                    settings.pop("credential", None)
                    settings["connection_id"] = secrets.token_hex(16)
                    if settings.get("credential_slot"):
                        secret = {}
                if (
                    name == "client_id"
                    and settings.get(name, "") != value
                    and settings.get("credential") == "oauth"
                ):
                    secret = self._secret(config, key)
                    for credential in (
                        "access_token",
                        "refresh_token",
                        "expires",
                        "scope",
                    ):
                        secret.pop(credential, None)
                    settings.pop("credential", None)
                    settings["connection_id"] = secrets.token_hex(16)
                settings[name] = value
            for name, allowed in (
                ("allow_write", DEFINITIONS[key][3]),
                ("allow_send", key == "gmail"),
            ):
                if name in options and allowed:
                    if not isinstance(options[name], bool):
                        raise ValueError("Choose a valid connection permission.")
                    settings[name] = options[name]
            if (
                options.get("allow_write") is False
                and options.get("allow_send") is not True
            ):
                settings["allow_send"] = False
            if settings.get("allow_send"):
                settings["allow_write"] = True
            for name in ("token", "client_secret"):
                if name not in options or not options[name]:
                    continue
                if name == "client_secret" and key not in READ_SCOPES:
                    continue
                value = _text_option(options[name], 8192)
                if not value:
                    continue
                if not value.isascii() or any(char.isspace() for char in value):
                    raise ValueError("Paste a provider credential without spaces.")
                secret = self._secret(config, key) if secret is None else secret
                if name == "token":
                    secret = {
                        "token": value,
                        **{
                            key: secret[key]
                            for key in ("client_secret",)
                            if key in secret
                        },
                    }
                    settings["credential"] = "token"
                    settings["connection_id"] = secrets.token_hex(16)
                else:
                    secret[name] = value
            settings.setdefault("connection_id", secrets.token_hex(16))
            if key == "dragon":
                _configure_dragon_export(settings, options)
            config["sources"][key] = settings
            if secret is not None:
                self._commit_credential(config, existing, key, secret)
            else:
                self._write(config)
            return self._public(key, settings)

    def disconnect(self, source):
        key = connection_key(source)
        with _CONFIG_LOCK:
            config = self._load()
            prior = config["sources"].pop(key, None) or {}
            self._pending_auth.pop(key, None)
            self._write(config)
            slots = set(config.get("keychain_slots", {}).get(key, []))
            if prior.get("credential_slot"):
                slots.add(prior["credential_slot"])
            if slots:
                self._retire_slots(config, key, slots)
            return self._public(key, {})

    def forget_credentials(self):
        with _CONFIG_LOCK:
            config = self._load()
            if config.get("keychain_id"):
                for key in DEFINITIONS:
                    slots = set(config.get("keychain_slots", {}).get(key, []))
                    slot = config["sources"].get(key, {}).get("credential_slot")
                    if slot:
                        slots.add(slot)
                    if slots:
                        self._retire_slots(config, key, slots)
            for settings in config["sources"].values():
                settings.pop("credential", None)
                settings.pop("credential_slot", None)
                settings.pop("workspace_export", None)
                if "connection_id" in settings:
                    settings["connection_id"] = secrets.token_hex(16)
            self._pending_auth.clear()
            if self.path.exists():
                self._write(config)

    def authorization_url(self, source, callback_url):
        key = connection_key(source)
        redirect_uri = _callback(callback_url)
        with _CONFIG_LOCK:
            settings = self._load()["sources"].get(key, {})
            client_id = settings.get("client_id")
            if key not in READ_SCOPES or not client_id:
                raise ValueError("Enter a Google OAuth desktop client ID first.")
            scopes = list(READ_SCOPES[key])
            if settings.get("allow_write") and key in WRITE_SCOPES:
                scopes.append(WRITE_SCOPES[key])
            if key == "gmail" and settings.get("allow_send"):
                scopes.append("gmail.send")
            verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
            challenge = base64.urlsafe_b64encode(
                hashlib.sha256(verifier.encode()).digest()
            )
            self._pending_auth[key] = (
                state,
                verifier,
                client_id,
                redirect_uri,
                time.monotonic(),
            )
            return (
                GOOGLE_AUTHORIZE
                + "?"
                + urlencode(
                    {
                        "client_id": client_id,
                        "redirect_uri": redirect_uri,
                        "response_type": "code",
                        "state": state,
                        "code_challenge": challenge.decode().rstrip("="),
                        "code_challenge_method": "S256",
                        "scope": " ".join(GOOGLE_SCOPE + scope for scope in scopes),
                        "access_type": "offline",
                        "prompt": "consent",
                    }
                )
            )

    def complete_authorization(self, source, callback_url, code, state):
        key = connection_key(source)
        redirect_uri = _callback(callback_url)
        with _CONFIG_LOCK:
            pending = self._pending_auth.get(key)
            if (
                not pending
                or not isinstance(state, str)
                or not secrets.compare_digest(state, pending[0])
                or redirect_uri != pending[3]
                or time.monotonic() - pending[4] > 900
                or not isinstance(code, str)
                or not code
            ):
                raise ValueError(
                    "This Google authorization expired or could not be verified."
                )
            self._pending_auth.pop(key, None)
            config = self._load()
            settings = dict(config["sources"].get(key, {}))
            if settings.get("client_id") != pending[2]:
                raise ValueError("The Google OAuth client changed during sign-in.")
            secret = self._secret(config, key)
        response = self.http(
            GOOGLE_TOKEN,
            form={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": pending[2],
                "redirect_uri": redirect_uri,
                "code_verifier": pending[1],
                **_client_secret(secret),
            },
        )
        if not isinstance(response, dict) or not response.get("refresh_token"):
            raise ValueError(
                "Google did not provide a refresh token. Reconnect and grant offline access."
            )
        updated = _oauth_response(response, _client_secret(secret))
        with _CONFIG_LOCK:
            config = self._load()
            existing = {**config, "sources": dict(config["sources"])}
            if settings != config["sources"].get(key, {}):
                raise ValueError(
                    "The connection changed during Google sign-in. Try again."
                )
            settings.update(credential="oauth", connection_id=secrets.token_hex(16))
            config["sources"][key] = settings
            self._commit_credential(config, existing, key, updated)
            return self._public(key, settings)

    def token(self, source, permission="read"):
        key = connection_key(source)
        lock = self._refresh_locks.get(key)
        if lock:
            with lock:
                return self._authorized_token(key, permission)
        return self._authorized_token(key, permission)

    def _authorized_token(self, key, permission):
        with _CONFIG_LOCK:
            config = self._load()
            settings = config["sources"].get(key, {})
            if permission == "send" and not (
                key == "gmail" and settings.get("allow_send")
            ):
                raise ValueError("Enable Gmail send on approval and reconnect first.")
            if permission in ("write", "draft") and not settings.get("allow_write"):
                raise ValueError("Enable approved writes for this connection first.")
            if permission not in ("read", "write", "draft", "send"):
                raise ValueError("Choose a valid connector permission.")
            if not settings.get("credential"):
                raise ValueError("Connect this provider first.")
            secret = self._secret(config, key)
            if settings["credential"] == "token" and secret.get("token"):
                return secret["token"]
            if not secret.get("refresh_token"):
                raise ValueError("Reconnect this provider to refresh its credential.")
        if secret.get("expires", 0) <= time.time() + 60:
            response = self.http(
                GOOGLE_TOKEN,
                form={
                    "grant_type": "refresh_token",
                    "refresh_token": secret["refresh_token"],
                    "client_id": settings["client_id"],
                    **_client_secret(secret),
                },
            )
            secret = _oauth_response(response, secret)
            with _CONFIG_LOCK:
                config = self._load()
                if settings != config["sources"].get(key, {}):
                    raise ValueError(
                        "The connection changed during credential refresh."
                    )
                self._save_secret(config, key, secret)
        if permission == "send":
            required = ("gmail.send",)
        elif permission != "read" and key in WRITE_SCOPES:
            required = (WRITE_SCOPES[key],)
        else:
            required = READ_SCOPES.get(key, ())
        granted = set(secret.get("scope", "").split())
        if not all(GOOGLE_SCOPE + scope in granted for scope in required):
            raise ValueError("Reconnect and grant the required provider permission.")
        return secret["access_token"]

    def adapters(self):
        from cloud_adapters import CloudAdapter
        from cloud_conversation_sources import (
            DragonAdapter,
            read_dragon,
            read_fireflies,
            read_slack,
        )
        from cloud_google_sources import read_calendar, read_drive, read_gmail
        from cloud_work_sources import read_asana, read_hubspot, read_notion
        from local_folder_connector import FolderConnector

        readers = {
            "gmail": read_gmail,
            "calendar": read_calendar,
            "drive": read_drive,
            "hubspot": read_hubspot,
            "notion": read_notion,
            "asana": read_asana,
            "slack": read_slack,
            "transcripts": read_fireflies,
            "dragon": read_dragon,
        }
        sources = {
            DEFINITIONS[key][0]: (DragonAdapter if key == "dragon" else CloudAdapter)(
                self, key, reader
            )
            for key, reader in readers.items()
        }
        sources[LOCAL_SOURCE] = FolderConnector(
            lambda: self.options(LOCAL_SOURCE)["paths"],
            exclude=(self.path.parent,),
            reserved_files=lambda: (self.dragon_export().get("path"),),
        )
        return sources


def _configure_dragon_export(settings, options):
    from dragon_workspace_export import read_workspace_export

    current = settings.get("workspace_export", {})
    epoch = settings["connection_id"]
    changed_account = current.get("epoch") != epoch
    if changed_account:
        settings.pop("workspace_export", None)
    if "export_path" not in options:
        return
    path = _text_option(options["export_path"], 4096)
    if not path:
        settings.pop("workspace_export", None)
        return
    if options.get("export_confirmation") is not True:
        if path == current.get("path"):
            return
        raise ValueError(
            "Confirm this export came from the Dragon workspace linked here."
        )
    if not settings.get("credential"):
        raise ValueError("Save the Dragon connection before attaching an export.")
    path, fingerprint, _ = read_workspace_export(path)
    settings["workspace_export"] = {"path": path, "digest": fingerprint, "epoch": epoch}


def _text_option(value, max_length):
    if (
        not isinstance(value, str)
        or len(value) > max_length
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("Enter a valid connection setting.")
    return value.strip()


def _https_endpoint(value):
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError(
            "Enter an HTTPS endpoint without credentials or query parameters."
        )
    return value


def _client_secret(secret):
    return (
        {"client_secret": secret["client_secret"]}
        if secret.get("client_secret")
        else {}
    )


def _oauth_response(response, previous):
    if not isinstance(response, dict) or not isinstance(
        response.get("access_token"), str
    ):
        raise ProviderError("Google did not return a valid OAuth credential.")
    try:
        expires = time.time() + int(response.get("expires_in", 3600))
    except (ValueError, TypeError):
        raise ProviderError("Google returned an invalid credential lifetime.") from None
    return {
        **_client_secret(previous),
        "access_token": response["access_token"],
        "refresh_token": response.get("refresh_token", previous.get("refresh_token")),
        "scope": response.get("scope") or previous.get("scope", ""),
        "expires": expires,
    }
