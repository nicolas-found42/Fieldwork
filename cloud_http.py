"""Bounded HTTPS transport for provider adapters."""

import json
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ProviderError(ValueError):
    def __init__(
        self, message, status=None, data=None, *, retry_after=0, transient=False
    ):
        super().__init__(message)
        self.status = status
        self.data = data or {}
        self.retry_after = retry_after
        self.transient = transient


def retry_after_seconds(value):
    if not value:
        return 0
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        try:
            deadline = parsedate_to_datetime(value)
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=UTC)
            seconds = int((deadline - datetime.now(UTC)).total_seconds()) + 1
        except (TypeError, ValueError, OverflowError):
            return 0
    return max(0, min(seconds, 31_536_000))


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        return None


class ProviderHTTP:
    def __init__(self, *, timeout=15, max_bytes=32 * 1024 * 1024):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.opener = build_opener(NoRedirects())

    def __call__(
        self,
        url,
        *,
        token="",
        query=None,
        payload=None,
        form=None,
        headers=None,
        response="json",
        method=None,
        timeout=None,
    ):
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
        ):
            raise ValueError("Provider endpoints must use HTTPS.")
        if query:
            url += ("&" if parts.query else "?") + urlencode(query, doseq=True)
        request_headers = {"Accept": "application/json", "User-Agent": "Fieldwork/1"}
        request_headers.update(headers or {})
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        body = None
        if isinstance(payload, bytes):
            body = payload
        elif payload is not None:
            request_headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        elif form is not None:
            request_headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(form).encode()
        try:
            with self.opener.open(
                Request(url, data=body, headers=request_headers, method=method),
                timeout=self.timeout if timeout is None else timeout,
            ) as reply:
                raw = reply.read(self.max_bytes + 1)
        except HTTPError as error:
            retry_after = retry_after_seconds(error.headers.get("Retry-After"))
            try:
                details = json.loads(error.read(128 * 1024))
            except (OSError, ValueError):
                details = {}
            finally:
                error.close()
            message = (
                "The provider rate limit was reached. Sync will retry."
                if error.code == 429
                else f"The provider returned HTTP {error.code}."
            )
            raise ProviderError(
                message, error.code, details, retry_after=retry_after
            ) from None
        except (OSError, URLError):
            raise ProviderError(
                "The provider could not be reached. Sync will retry.", transient=True
            ) from None
        if len(raw) > self.max_bytes:
            raise ProviderError(
                "The provider response exceeded the download size limit."
            )
        if response == "bytes":
            return raw
        if response == "mcp" and raw.lstrip().startswith((b"event:", b"data:", b":")):
            request_id = payload.get("id") if isinstance(payload, dict) else None
            raw = _mcp_response(raw, request_id)
        if not raw.strip() and response == "empty":
            return {}
        try:
            return json.loads(raw)
        except ValueError:
            raise ProviderError("The provider returned an invalid response.") from None


def _mcp_response(response, request_id):
    result = []
    for line in [*response.splitlines(), b""]:
        if line.startswith(b"data:"):
            result.append(line[5:].lstrip())
        elif not line and result:
            data = b"\n".join(result)
            result.clear()
            try:
                call = json.loads(data)
            except ValueError:
                continue
            if (
                isinstance(call, dict)
                and "id" in call
                and (request_id is None or call["id"] == request_id)
            ):
                return data
    return b""
