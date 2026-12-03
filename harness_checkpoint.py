"""Keep completed inference results across crashes inside one job stage."""

import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from math import isfinite
from threading import Lock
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
        self.lock = Lock()
        self.parallel_reused = None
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
        with self.lock:
            if record := self.records.get(identity):
                if observation is not None:
                    observation.update(
                        cached=True,
                        seconds=record["seconds"],
                        revision=record.get("revision"),
                    )
                if identity in self.previous_calls and identity not in self.reused:
                    if self.parallel_reused is None:
                        self.reused_seconds += record["seconds"]
                    else:
                        self.parallel_reused = max(
                            self.parallel_reused, record["seconds"]
                        )
                    self.reused.add(identity)
                return record["response"]
            available = min(timeout, self.deadline - monotonic() - self.reused_seconds)
        if available <= 0:
            raise TimeoutError("Local inference exceeded its saved job budget.")
        began = monotonic()
        result = generate(payload, timeout=available, expected_digest=expected_digest)
        record = {"response": result, "seconds": monotonic() - began}
        if observation is not None:
            observation["seconds"] = record["seconds"]
            if observation.get("revision"):
                record["revision"] = observation["revision"]
        with self.lock:
            self.records[identity] = record
            self.save()
        return result

    @contextmanager
    def parallel_calls(self):
        """Count cached calls once for time their current replay did not spend."""
        began = monotonic()
        self.parallel_reused = 0
        try:
            yield
        finally:
            self.reused_seconds += max(0, self.parallel_reused - (monotonic() - began))
            self.parallel_reused = None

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
