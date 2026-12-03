"""Provider writes for an already approved, immutable outbox payload."""

import base64
import html
import json
import re
from datetime import UTC, date, datetime, time
from email.message import EmailMessage
from email.policy import SMTP
from urllib.parse import parse_qsl, quote, urlencode, urlsplit
from uuid import uuid4

from cloud_http import ProviderError, ProviderHTTP
from outputs import INLINE_REFERENCE, MAILBOX, MIME_TYPES, export_artifact


class DeliveryError(Exception):
    def __init__(self, message, status="failed"):
        super().__init__(message)
        self.status = status


class ProviderHTTPError(DeliveryError):
    def __init__(self, status, *, write):
        self.http_status = status
        # A timeout or server error can follow a committed create. Treat redirects
        # as uncertain as well, without following them or exposing credentials.
        uncertain = write and (status >= 500 or status == 408 or status < 400)
        needs_connection = status in (401, 403)
        detail = f"Provider returned HTTP {status}."
        if uncertain:
            detail += " Check the destination before resolving the delivery."
        elif needs_connection:
            detail += " Check the account and its write access."
        elif status == 429:
            detail += " Wait for the provider rate limit before retrying."
        super().__init__(
            detail,
            "uncertain"
            if uncertain
            else "awaiting_connection"
            if needs_connection
            else "failed",
        )


_HTTP = ProviderHTTP(timeout=20, max_bytes=2_000_000)


def request(method, url, token, *, body=None, headers=None, write=False):
    """Classify a shared transport result by whether it could have created an item."""
    try:
        mcp = isinstance(body, dict) and body.get("jsonrpc") == "2.0"
        response = _HTTP(
            url,
            token=token,
            payload=body,
            headers=headers,
            method=method,
            response="mcp" if mcp else "json",
        )
        if not isinstance(response, dict):
            raise TypeError("Provider result must be an object")
        if mcp and response.get("id") != body.get("id"):
            raise ValueError("MCP response ID does not match")
        return response
    except ProviderError as exc:
        if exc.status is not None:
            raise ProviderHTTPError(exc.status, write=write) from None
    except (OSError, TypeError, ValueError):
        pass
    raise DeliveryError(
        "No confirmed provider response. Check the destination before resolving the delivery."
        if write
        else "Could not read the provider response. Try again when connected.",
        "uncertain" if write else "failed",
    ) from None


ROUTES = {
    "Gmail drafts": ("gmail", "draft", "create_draft"),
    "Gmail sent": ("gmail", "send", "send_email"),
    "Drive documents": ("drive", "write", "create_document"),
    "Google Slides": ("drive", "write", "create_presentation"),
    "Drive presentations": ("drive", "write", "create_presentation"),
    "HubSpot notes": ("hubspot", "write", "create_note"),
    "HubSpot tasks": ("hubspot", "write", "create_tasks"),
    "Asana tasks": ("asana", "write", "create_tasks"),
    "Notion": ("notion", "write", "create_page"),
    "Taming the Dragon": ("dragon", "write", "add_to_work_plan"),
}
OPTIONS = {
    "drive": ("folder_id",),
    "asana": ("project_id", "workspace_id"),
    "notion": ("page_id",),
    "hubspot": ("portal_id", "owner_id"),
    "dragon": ("base_url", "category"),
}
OBJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,200}\Z")
NUMERIC_ID = re.compile(r"[0-9]{1,30}\Z")
CREDENTIAL_PARAMETER = re.compile(
    r"access[_-]?token|api[_-]?key|auth|authorization|code|credential|key|password|"
    r"secret|sig|signature|token|x-amz-.+|x-goog-.+",
    re.IGNORECASE,
)


def public_url(value):
    if (
        not isinstance(value, str)
        or len(value) > 2048
        or re.search(r"[\x00-\x20\x7f\\]", value)
    ):
        return ""
    try:
        parts = urlsplit(value)
        if not (
            parts.scheme == "https"
            and parts.hostname
            and len(parts.hostname) <= 253
            and not (parts.username or parts.password)
        ):
            return ""
        params = (*parse_qsl(parts.query), *parse_qsl(parts.fragment))
        if not any(CREDENTIAL_PARAMETER.fullmatch(key) for key, _ in params):
            return value
    except ValueError:
        pass
    return ""


def object_id(value, pattern=OBJECT_ID):
    value = str(value or "")
    return value if pattern.fullmatch(value) else ""


def receipt(value, *, key="id", url="", expected=OBJECT_ID):
    if not isinstance(value, dict) or not (
        identity := object_id(value.get(key), expected)
    ):
        raise DeliveryError(
            "The provider response has no usable receipt. Check the destination before resolving the delivery.",
            "uncertain",
        )
    return {"id": identity, "url": public_url(url)}


def iso_due(task):
    value = task.get("due") or ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return None


def task_notes(task, payload):
    return "\n".join(
        filter(
            None,
            [
                f"Approved in Fieldwork from {payload['title']}.",
                f"Due wording: {task['due']}"
                if task.get("due") and not iso_due(task)
                else "",
                f"Owner: {task['owner']}" if task.get("owner") else "",
                "Sources: " + ", ".join(task["source_ids"])
                if task.get("source_ids")
                else "",
            ],
        )
    )


def artifact(payload):
    data = {"title": payload["title"], "body": payload["body"], "kind": payload["kind"]}
    data["output"] = {
        "source_ids": payload.get("source_ids", ()),
        "slides": payload.get("slides", []),
    }
    return export_artifact(data, payload["format"])[2]


class Delivery:
    def __init__(self, connections, transport=request):
        self.connections = connections
        self.transport = transport

    def binding(self, destination):
        provider = ROUTES[destination][0]
        options = self.connections.options(provider)
        return {
            "connection_id": options.get("connection_id", "")
            if options.get("status", "connected") == "connected"
            else "",
            **{key: options.get(key, "") for key in OPTIONS.get(provider, ())},
        }

    def deliver(self, destination, payload, *, key, approved_at, checkpoint):
        if destination not in ROUTES:
            raise DeliveryError("This destination has no delivery adapter.")
        provider, permission, operation = ROUTES[destination]
        if payload.get("operation") != operation:
            raise DeliveryError(
                "The approved operation does not match its destination."
            )
        options = self.binding(destination)
        bound = payload.get("_delivery_binding", {})
        if not bound.get("connection_id"):
            raise DeliveryError(
                "Connect this destination, then choose Continue delivery in Activity.",
                "awaiting_connection",
            )
        try:
            token = self.connections.token(provider, permission)
        except (OSError, ValueError, RuntimeError) as exc:
            # Connection errors may mention credential metadata. Use a safe status.
            raise DeliveryError(
                f"Connect {provider} and allow the approved {permission} operation in Sources.",
                "awaiting_connection",
            ) from exc
        if not token:
            raise DeliveryError(
                f"Connect {provider} in Sources.", "awaiting_connection"
            )
        if self.binding(destination) != options:
            raise DeliveryError(
                "The provider connection changed during delivery. Retry after checking Sources.",
                "awaiting_connection",
            )
        checkpoint.bind(options, bound)
        method = getattr(self, provider)
        method(
            operation,
            payload,
            token,
            {**options, "destination": destination},
            checkpoint,
            key,
            approved_at,
        )

    def gmail(self, operation, payload, token, options, checkpoint, key, approved_at):
        addresses = [payload.get("to", ""), *payload.get("cc", [])]
        if any(not MAILBOX.fullmatch(address) for address in addresses):
            raise DeliveryError("The approved email has an invalid mailbox.")
        message = EmailMessage(policy=SMTP)
        message["To"] = addresses[0]
        if len(addresses) > 1:
            message["Cc"] = ", ".join(addresses[1:])
        message["Subject"] = payload["subject"]
        message["Message-ID"] = f"<fieldwork-{key}@fieldwork.invalid>"
        message.set_content(payload["body"])
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        is_draft = operation == "create_draft"
        resource = "drafts" if is_draft else "messages/send"
        body = {"message": {"raw": raw}} if is_draft else {"raw": raw}

        def push():
            result = self.transport(
                "POST",
                f"https://gmail.googleapis.com/gmail/v1/users/me/{resource}",
                token,
                body=body,
                write=True,
            )
            link_id = (
                result.get("message", {}).get("id", "")
                if is_draft
                else result.get("id", "")
            )
            section = "drafts" if is_draft else "sent"
            url = (
                f"https://mail.google.com/mail/u/0/#{section}/{quote(str(link_id), safe='')}"
                if object_id(link_id)
                else ""
            )
            return receipt(result, url=url)

        checkpoint.push("email", push)

    def drive(self, operation, payload, token, options, checkpoint, key, approved_at):
        media = artifact(payload)
        slides = operation == "create_presentation"
        native = "presentation" if slides else "document"
        media_type = MIME_TYPES[payload["format"]]
        original_format = options["destination"] == "Drive presentations"
        meta = {
            "name": payload["title"] + (".pptx" if original_format else ""),
            "mimeType": media_type
            if original_format
            else f"application/vnd.google-apps.{native}",
            "appProperties": {"fieldworkDelivery": key},
        }
        if options.get("folder_id"):
            if not object_id(options["folder_id"]):
                raise DeliveryError("Choose a valid Drive folder ID in Sources.")
            meta["parents"] = [options["folder_id"]]
        boundary = f"fieldwork_{uuid4().hex}"
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + json.dumps(meta, ensure_ascii=False).encode("utf-8")
            + f"\r\n--{boundary}\r\nContent-Type: {media_type}\r\n\r\n".encode()
            + media
            + f"\r\n--{boundary}--\r\n".encode()
        )

        def result_receipt(result):
            identity = object_id(result.get("id"))
            fallback = (
                f"https://drive.google.com/file/d/{identity}/view"
                if original_format
                else f"https://docs.google.com/{native}/d/{identity}/edit"
            )
            link = public_url(result.get("webViewLink")) or fallback
            return receipt(result, url=link)

        def push():
            query = urlencode(
                {
                    "uploadType": "multipart",
                    "fields": "id,webViewLink,mimeType",
                    "supportsAllDrives": "true",
                }
            )
            result = self.transport(
                "POST",
                f"https://www.googleapis.com/upload/drive/v3/files?{query}",
                token,
                body=body,
                headers={"Content-Type": f"multipart/related; boundary={boundary}"},
                write=True,
            )
            return result_receipt(result)

        def recover():
            query = urlencode(
                {
                    "q": f"trashed = false and appProperties has {{ key='fieldworkDelivery' and value='{key}' }}",
                    "fields": "files(id,webViewLink,mimeType),nextPageToken",
                    "pageSize": "2",
                    "supportsAllDrives": "true",
                    "includeItemsFromAllDrives": "true",
                }
            )
            result = self.transport(
                "GET", f"https://www.googleapis.com/drive/v3/files?{query}", token
            )
            files = result.get("files", [])
            if len(files) == 1 and not result.get("nextPageToken"):
                return result_receipt(files[0])
            return None

        checkpoint.push("file", push, recover)

    def _hubspot_deal(self, payload, token):
        if payload.get("hubspot_deal_id"):
            if not (identity := object_id(payload["hubspot_deal_id"], NUMERIC_ID)):
                raise DeliveryError("The approved HubSpot deal ID is invalid.")
            return identity
        if not (deal := payload.get("deal", "").strip()):
            raise DeliveryError(
                "Choose a vault account with a synced HubSpot deal for this approval."
            )
        result = self.transport(
            "POST",
            "https://api.hubapi.com/crm/v3/objects/deals/search",
            token,
            body={
                "filterGroups": [
                    {
                        "filters": [
                            {
                                "propertyName": "dealname",
                                "operator": "EQ",
                                "value": deal,
                            }
                        ]
                    }
                ],
                "properties": ["dealname"],
                "limit": 2,
            },
        )
        matches = [
            entry
            for entry in result.get("results", [])
            if entry.get("properties", {}).get("dealname") == deal
        ]
        identity = (
            object_id(matches[0].get("id"), NUMERIC_ID) if len(matches) == 1 else ""
        )
        if not identity or result.get("total") != 1 or result.get("paging"):
            raise DeliveryError(
                "The approved deal does not match exactly one HubSpot deal. Sync its ID and review a new draft."
            )
        return identity

    def hubspot(self, operation, payload, token, options, checkpoint, key, approved_at):
        note = operation == "create_note"
        records = [None] if note else payload.get("tasks", [])
        if not records:
            raise DeliveryError("This draft has no reviewed tasks to deliver.")
        deal_id = checkpoint.metadata(
            "deal_id", lambda: self._hubspot_deal(payload, token)
        )
        object_type = "notes" if note else "tasks"

        # HubSpot's documented default note-to-deal and task-to-deal types.
        type_id = 214 if note else 216
        associations = [
            {
                "to": {"id": deal_id},
                "types": [
                    {
                        "associationCategory": "HUBSPOT_DEFINED",
                        "associationTypeId": type_id,
                    }
                ],
            }
        ]
        portal = object_id(options.get("portal_id"), NUMERIC_ID)
        url = (
            f"https://app.hubspot.com/contacts/{portal}/record/0-3/{deal_id}"
            if portal
            else ""
        )

        for index, task in enumerate(records):
            if note:
                body = html.escape(INLINE_REFERENCE.sub("", payload["body"])).replace(
                    "\n", "<br>"
                )
                if len(body) > 65_536:
                    raise DeliveryError(
                        "The approved note exceeds HubSpot's 65,536 character limit."
                    )
                properties = {"hs_timestamp": approved_at, "hs_note_body": body}
            else:
                due = iso_due(task)
                stamp = (
                    datetime.combine(due, time(17), UTC).isoformat()
                    if due
                    else approved_at
                )
                properties = {
                    "hs_timestamp": stamp,
                    "hs_task_subject": task["title"],
                    "hs_task_body": html.escape(task_notes(task, payload)).replace(
                        "\n", "<br>"
                    ),
                    "hs_task_status": "NOT_STARTED",
                    "hs_task_type": "TODO",
                    "hs_task_priority": {"high": "HIGH", "low": "LOW"}.get(
                        payload.get("priority"), "MEDIUM"
                    ),
                }
                if task.get("owner", "").casefold() in ("self", "me") and (
                    owner := object_id(options.get("owner_id"), NUMERIC_ID)
                ):
                    properties["hubspot_owner_id"] = owner

            def push(properties=properties):
                return receipt(
                    self.transport(
                        "POST",
                        f"https://api.hubapi.com/crm/v3/objects/{object_type}",
                        token,
                        body={"properties": properties, "associations": associations},
                        write=True,
                    ),
                    expected=NUMERIC_ID,
                    url=url,
                )

            checkpoint.push(f"{object_type}-{index}", push)

    def asana(self, operation, payload, token, options, checkpoint, key, approved_at):
        project = object_id(options.get("project_id"), NUMERIC_ID)
        workspace = object_id(options.get("workspace_id"), NUMERIC_ID)
        if not (project or workspace):
            raise DeliveryError(
                "Choose an Asana project or workspace ID in Sources.",
                "awaiting_connection",
            )
        if not payload.get("tasks"):
            raise DeliveryError("This draft has no reviewed tasks to deliver.")
        for index, task in enumerate(payload["tasks"]):
            args = {
                "name": task["title"],
                "notes": task_notes(task, payload),
                "completed": False,
            }
            if project:
                args["projects"] = [project]
            else:
                args["workspace"] = workspace
            if due := iso_due(task):
                args["due_on"] = due.isoformat()
            if task.get("owner", "").casefold() in ("self", "me"):
                args["assignee"] = "me"

            def push(args=args):
                result = self.transport(
                    "POST",
                    "https://app.asana.com/api/1.0/tasks?opt_fields=gid,permalink_url",
                    token,
                    body={"data": args},
                    write=True,
                ).get("data", {})
                return receipt(
                    result,
                    key="gid",
                    url=result.get("permalink_url", ""),
                    expected=NUMERIC_ID,
                )

            checkpoint.push(f"task-{index}", push)

    def notion(self, operation, payload, token, options, checkpoint, key, approved_at):
        parent = object_id(options.get("page_id"))
        if not parent:
            raise DeliveryError(
                "Choose a Notion parent page ID in Sources.", "awaiting_connection"
            )
        markdown = INLINE_REFERENCE.sub("", payload["body"])
        title = payload["title"]
        # The provider uses the explicit title property for a page parent.
        if markdown.startswith(f"# {title}\n"):
            markdown = markdown.split("\n", 1)[1].lstrip("\n")
        body = {
            "parent": {"type": "page_id", "page_id": parent},
            "properties": {
                "title": {
                    "type": "title",
                    "title": [{"type": "text", "text": {"content": title}}],
                }
            },
            "markdown": markdown,
        }

        def push():
            response = self.transport(
                "POST",
                "https://api.notion.com/v1/pages",
                token,
                body=body,
                headers={"Notion-Version": "2026-03-11"},
                write=True,
            )
            return receipt(response, url=response.get("url", ""))

        checkpoint.push("page", push)

    def dragon(self, operation, payload, token, options, checkpoint, key, approved_at):
        endpoint = options.get("base_url") or "https://taming-the-dragon.web.app/mcp"
        if (
            not public_url(endpoint)
            or urlsplit(endpoint).query
            or urlsplit(endpoint).fragment
        ):
            raise DeliveryError(
                "Choose a valid Taming the Dragon MCP endpoint in Sources.",
                "awaiting_connection",
            )
        category = (
            options.get("category")
            or payload.get("account_label")
            or payload.get("org")
            or "Fieldwork"
        )[:200]
        priority = {"high": 1, "low": 3}.get(payload.get("priority"), 2)
        preface = {"category": category, "bucket": "next", "priority": priority}
        url = public_url(payload.get("_artifact_url", ""))

        def push(identity, args):
            def write():
                response = self.transport(
                    "POST",
                    endpoint,
                    token,
                    headers={
                        "Accept": "application/json, text/event-stream",
                        "MCP-Protocol-Version": "2025-03-26",
                    },
                    body={
                        "jsonrpc": "2.0",
                        "id": f"{key}-{identity}",
                        "method": "tools/call",
                        "params": {"name": "tasks_create", "arguments": args},
                    },
                    write=True,
                )
                if response.get("error"):
                    code = response["error"].get("code")
                    if code in (-32600, -32601, -32602):
                        raise DeliveryError(
                            "Dragon refused the approved task. Check the connection and task fields."
                        )
                    raise DeliveryError(
                        "Dragon returned an uncertain result. Check its task list before resolving.",
                        "uncertain",
                    )
                result = response.get("result", {})
                try:
                    value = json.loads(
                        next(
                            item["text"]
                            for item in result["content"]
                            if item.get("type") == "text"
                        )
                    )
                except (KeyError, StopIteration, TypeError, ValueError):
                    value = {}
                if result.get("isError"):
                    error = (
                        value.get("error", {}).get("code", "")
                        if isinstance(value, dict)
                        else ""
                    )
                    if error in (
                        "invalid_input",
                        "invalid_argument",
                        "invalid_request",
                        "validation_error",
                        "access_denied",
                        "permission_denied",
                    ):
                        raise DeliveryError(
                            "Dragon refused the approved task. Check the connection and task fields."
                        )
                    raise DeliveryError(
                        "Dragon returned an uncertain result. Check its task list before resolving.",
                        "uncertain",
                    )
                return receipt(value)

            return checkpoint.push(identity, write)

        if payload["kind"] != "task":
            notes = INLINE_REFERENCE.sub("", payload["body"])
            # Dragon's notes field is limited to 20,000 characters. The full
            # draft remains in Fieldwork and its primary artifact, when linked.
            if len(notes) > 19_500:
                notes = (
                    notes[:19_500]
                    + "\n\nFull approved draft is available in Fieldwork."
                )
            args = {
                **preface,
                "title": payload["title"][:500],
                "notes": notes,
                "type": "email" if payload["kind"] == "email" else "draft",
                "status": "done",
                "bucket": "reference",
            }
            if url:
                args["artifactRef"] = {"url": url, "title": payload["title"][:150]}
            push("approved-output", args)

        for index, task in enumerate(payload.get("tasks", [])):
            args = {
                **preface,
                "title": task["title"][:500],
                "notes": task_notes(task, payload)[:20_000],
                "type": "plan",
            }
            if due := iso_due(task):
                args["due"] = due.isoformat()
            if url:
                args["artifactRef"] = {"url": url, "title": payload["title"][:150]}
            push(f"task-{index}", args)
        if payload["kind"] == "task" and not payload.get("tasks"):
            raise DeliveryError("This draft has no reviewed tasks to deliver.")
