"""Keep completed inference results across crashes inside one job stage."""

import hashlib
import json
import os
import re
import tempfile
from math import isfinite
from time import monotonic


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


class StageCheckpoint:
    def __init__(self, directory, job_id, revision, remaining_seconds):
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("Invalid job checkpoint ID.")
        self.path = directory / f"{job_id}.json"
        self.stage = fingerprint(revision)
        self.deadline = monotonic() + remaining_seconds
        self.reused_seconds = 0
        self.records = {}
        self.reused = set()
        if self.path.exists():
            try:
                state = json.loads(self.path.read_text(encoding="utf-8"))
                if state.get("stage") == self.stage:
                    self.records = {
                        identity: record
                        for identity, record in state["calls"].items()
                        if isinstance(record, dict)
                        and isinstance(record.get("response"), str)
                        and type(record.get("seconds")) in (float, int)
                        and isfinite(record["seconds"])
                        and record["seconds"] >= 0
                    }
            except (ValueError, KeyError, AttributeError):
                # The workflow database is the durable stage boundary. A corrupt
                # optional job journal can be reconstructed from that boundary.
                pass
        self.previous_calls = set(self.records)

    def call(self, generate, payload, timeout, expected_digest, *, observation=None):
        identity = fingerprint([payload, expected_digest])
        if record := self.records.get(identity):
            if observation is not None:
                observation.update(
                    cached=True,
                    seconds=record["seconds"],
                    revision=record.get("revision"),
                )
            if identity in self.previous_calls and identity not in self.reused:
                self.reused_seconds += record["seconds"]
                self.reused.add(identity)
            return record["response"]
        available = min(timeout, self.deadline - monotonic() - self.reused_seconds)
        if available <= 0:
            raise TimeoutError("Local inference exceeded its saved job budget.")
        began = monotonic()
        result = generate(payload, timeout=available, expected_digest=expected_digest)
        self.records[identity] = {"response": result, "seconds": monotonic() - began}
        if observation is not None:
            observation["seconds"] = self.records[identity]["seconds"]
            if observation.get("revision"):
                self.records[identity]["revision"] = observation["revision"]
        self.save()
        return result

    def save(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"stage": self.stage, "calls": self.records}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def clear(self):
        self.path.unlink(missing_ok=True)
