"""Provision encrypted pilot workspaces and apply signed administrator policies."""

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from workspace_keychain import WorkspaceKeychain
from workspace_storage import (
    StorageError,
    Workspace,
    _keychain_account,
    open_workspace,
    revoke_managed_workspace,
)

_DEVICE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_SOURCE = re.compile(r"[A-Za-z][A-Za-z0-9 ._-]{0,79}")
_OPENSSL = "/usr/bin/openssl"
_POLL_SECONDS = 30
_PACKET_LIMIT = 16_384


def _canonical(data):
    return json.dumps(
        data, separators=(",", ":"), sort_keys=True, allow_nan=False
    ).encode()


def _write(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
            staged.close()
            temporary.replace(path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)


def _read(path, limit=_PACKET_LIMIT):
    with path.open("rb") as stream:
        value = stream.read(limit + 1)
    if len(value) > limit:
        raise StorageError("Managed workspace settings exceed the allowed size.")
    return value


def _validate_endpoint(value):
    url = urllib.parse.urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.fragment
        or url.query
        or url.path in ("", "/")
    ):
        raise StorageError("Enter an HTTPS URL for this device's signed policy.")
    return value


def _validate_device(value):
    if not isinstance(value, str) or not _DEVICE.fullmatch(value):
        raise StorageError(
            "Use up to 40 lowercase letters, numbers, and hyphens for the device ID."
        )
    return value


def _validate_policy(value):
    if not isinstance(value, dict) or set(value) != {
        "enabled_sources",
        "retention_days",
    }:
        raise StorageError(
            "A managed policy requires enabled sources and a retention window."
        )
    sources = value["enabled_sources"]
    days = value["retention_days"]
    if (
        not isinstance(sources, list)
        or len(sources) > 30
        or any(
            not isinstance(name, str) or not _SOURCE.fullmatch(name) for name in sources
        )
        or len(set(sources)) != len(sources)
        or (days is not None and (type(days) is not int or not 1 <= days <= 36_500))
    ):
        raise StorageError(
            "The signed managed policy contains an invalid source or retention value."
        )
    return value


def _validate_command(command, device):
    if (
        not isinstance(command, dict)
        or set(command) != {"device", "revision", "action", "policy"}
        or command["device"] != device
        or type(command["revision"]) is not int
        or not 1 <= command["revision"] <= 2**53 - 1
    ):
        raise StorageError("Invalid signed command or device.")
    if command["action"] == "policy":
        _validate_policy(command["policy"])
    elif command["action"] != "revoke" or command["policy"] is not None:
        raise StorageError("Unsupported managed workspace action.")
    return command


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, hdrs, newurl):
        return None


def fetch_policy(url):
    opener = urllib.request.build_opener(_NoRedirect())
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "Cache-Control": "no-cache"}
    )
    with opener.open(request, timeout=2) as response:
        if response.status != 200:
            return None
        data = response.read(_PACKET_LIMIT + 1)
    return data if len(data) <= _PACKET_LIMIT else None


def _verify(raw, device, public_key):
    try:
        packet = json.loads(raw)
        command = _validate_command(packet["command"], device)
        signature = base64.b64decode(packet["signature"], validate=True)
        if not signature or len(signature) > 1024:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError, binascii.Error):
        raise StorageError("Invalid managed workspace policy packet.") from None
    # OpenSSL reads a canonical payload from memory. The temporary file contains
    # only its public signature, so the policy never opens the vault to verify it.
    with NamedTemporaryFile(prefix="fieldwork-policy-") as signed:
        signed.write(signature)
        signed.flush()
        verified = subprocess.run(
            [
                _OPENSSL,
                "dgst",
                "-sha256",
                "-verify",
                str(public_key),
                "-signature",
                signed.name,
            ],
            input=_canonical(command),
            capture_output=True,
            check=False,
            timeout=5,
        )
    if verified.returncode:
        raise StorageError("Managed workspace policy has an invalid signature.")
    return command


@dataclass
class Management:
    directory: Path
    device: str
    endpoint: str
    account: bytes
    command: dict | None = None
    next_poll: float = 0

    @property
    def image(self):
        return self.directory / f"Workspace-{self.device}.sparsebundle"

    @property
    def public_key(self):
        return self.directory / "admin-public.pem"

    @property
    def cache(self):
        return self.directory / "last-policy.json"

    @classmethod
    def read(cls, profile):
        directory = Path(profile).expanduser().absolute()
        settings = directory.lstat()
        if (
            not stat.S_ISDIR(settings.st_mode)
            or settings.st_uid != os.getuid()
            or settings.st_mode & 0o077
        ):
            raise StorageError("Use an owner-only managed profile directory.")
        directory = directory.resolve()
        config = json.loads(_read(directory / "profile.json"))
        device = _validate_device(config["device"])
        endpoint = _validate_endpoint(config["endpoint"])
        key = _read(directory / "admin-public.pem")
        account = hashlib.sha256(key + b"\0" + device.encode()).hexdigest().encode()
        instance = cls(directory, device, endpoint, account)
        if instance.cache.exists():
            instance.command = _verify(
                _read(instance.cache), device, instance.public_key
            )
        return instance

    def poll(self):
        if self.revoked or time.monotonic() < self.next_poll:
            return
        self.next_poll = time.monotonic() + _POLL_SECONDS
        try:
            data = fetch_policy(self.endpoint)
            if not data:
                return
            command = _verify(data, self.device, self.public_key)
        except (StorageError, OSError, subprocess.SubprocessError):
            # An offline device or invalid response retains the last signed state.
            return
        if self.command is not None and command["revision"] <= self.command["revision"]:
            return
        try:
            _write(self.cache, data)
        except OSError:
            # Keep the verified state until the new revision is durable.
            return
        self.command = command

    @property
    def revoked(self):
        return self.command is not None and self.command["action"] == "revoke"

    def policy(self):
        if self.command is None or self.revoked:
            return {"enabled_sources": [], "retention_days": None}
        return self.command["policy"]


@dataclass(frozen=True)
class ManagedWorkspace(Workspace):
    management: Management

    def should_close(self):
        self.management.poll()
        return self.management.revoked

    def policy(self):
        return self.management.policy()


@contextmanager
def open_managed_workspace(profile):
    management = Management.read(profile)
    management.poll()
    if management.revoked:
        # Recover from an interruption after recording the revocation and before
        # the old service detached or removed its wrapping key.
        if (
            management.image.exists()
            and WorkspaceKeychain().get(
                _keychain_account(management.image, management.account)
            )
            is not None
        ):
            with open_workspace(
                encrypted_image=management.image, managed_account=management.account
            ) as underlying:
                _forget_credentials(underlying.path)
        revoke_managed_workspace(management.image, management.account)
        raise StorageError("This managed workspace has been revoked.")
    can_revoke = False
    try:
        with open_workspace(
            encrypted_image=management.image, managed_account=management.account
        ) as underlying:
            try:
                yield ManagedWorkspace(
                    underlying.path,
                    {
                        **underlying.description,
                        "kind": "managed",
                        "label": "Managed encrypted workspace",
                        "description": "This workspace follows the source and retention policy from your administrator.",
                        "managed": True,
                    },
                    management,
                )
            finally:
                if management.revoked:
                    _forget_credentials(underlying.path)
                    can_revoke = True
    finally:
        if can_revoke:
            revoke_managed_workspace(management.image, management.account)
            print("This managed workspace has been revoked.", flush=True)


def _forget_credentials(directory):
    from cloud_sources import CloudConnections

    CloudConnections(directory).forget_credentials()


def enroll(profile, device, endpoint, public_key):
    device = _validate_device(device)
    endpoint = _validate_endpoint(endpoint)
    pem = _read(public_key)
    if not pem.startswith(b"-----BEGIN PUBLIC KEY-----"):
        raise StorageError("Pass the administrator's PEM public key for this device.")
    profile = Path(profile).expanduser().absolute()
    profile.mkdir(mode=0o700)
    _write(profile / "admin-public.pem", pem)
    _write(
        profile / "profile.json", _canonical({"device": device, "endpoint": endpoint})
    )
    return profile


def sign(device, revision, private_key, *, policy=None, revoke=False):
    command = _validate_command(
        {
            "device": device,
            "revision": revision,
            "action": "revoke" if revoke else "policy",
            "policy": policy,
        },
        _validate_device(device),
    )
    try:
        result = subprocess.run(
            [_OPENSSL, "dgst", "-sha256", "-sign", str(private_key)],
            input=_canonical(command),
            capture_output=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        raise StorageError(
            "The administrator could not sign the managed policy."
        ) from None
    return _canonical(
        {
            "command": command,
            "signature": base64.b64encode(result.stdout).decode("ascii"),
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    enroll_parser = subcommands.add_parser(
        "enroll", help="Create a new managed workspace profile."
    )
    enroll_parser.add_argument("profile", type=Path)
    enroll_parser.add_argument("device")
    enroll_parser.add_argument("endpoint")
    enroll_parser.add_argument("public_key", type=Path)
    sign_parser = subcommands.add_parser(
        "sign", help="Sign a workspace policy or permanent revocation."
    )
    sign_parser.add_argument("device")
    sign_parser.add_argument("revision", type=int)
    sign_parser.add_argument("private_key", type=Path)
    action = sign_parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--policy", type=Path)
    action.add_argument("--revoke", action="store_true")
    try:
        args = parser.parse_args()
        if args.command == "enroll":
            print(enroll(args.profile, args.device, args.endpoint, args.public_key))
        else:
            policy = json.loads(_read(args.policy)) if args.policy else None
            packet = sign(
                args.device,
                args.revision,
                args.private_key,
                policy=policy,
                revoke=args.revoke,
            )
            sys.stdout.buffer.write(packet + b"\n")
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
