"""Headless simulated workload across 24 session and restart cycles, without provider sockets."""

import json
import socket
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desk import Desk


def main():
    prompts = (
        "Draft a partner brief about the inventory handoff.",
        "Draft a sales deck on the warehouse trial.",
        "Prepare an internal account brief for Fenwick Supply.",
        "Write a CRM note about the inventory handoff.",
    )
    with (
        tempfile.TemporaryDirectory() as workspace,
        patch.object(
            socket.socket,
            "connect",
            side_effect=AssertionError("Unexpected network call"),
        ),
    ):
        started = time.monotonic()
        desk = Desk(workspace)
        identities = set()
        for cycle in range(24):
            desk.action("session", {"active": True})
            desk.action(
                "request",
                {"account": "fenwick", "prompt": prompts[cycle % len(prompts)]},
            )
            for _ in range(1 + cycle % 6):
                desk.tick()
            with desk.tx() as db:
                row = db.execute(
                    "select id,stage,data from jobs order by rowid desc limit 1"
                ).fetchone()
                checkpoint = tuple(row)
            desk = Desk(workspace)
            with desk.tx() as db:
                row = db.execute(
                    "select id,stage,data from jobs where id=?", (checkpoint[0],)
                ).fetchone()
                assert tuple(row) == checkpoint
            while desk.tick():
                pass
            state = desk.action("session", {"active": False})
            assert len(state["jobs"]) == cycle + 1
            assert all(job["stage"] == "ready" for job in state["jobs"])
            assert not state["outbox"]
            identities.add(checkpoint[0])
        assert len(identities) == 24
        metric = state["metrics"]["offline_completion"]
        assert (metric["numerator"], metric["denominator"]) == (24, 24), metric
        result = {
            "sessions": 24,
            "persisted_jobs": len(identities),
            "mock_deliveries": len(state["outbox"]),
            "elapsed_seconds": round(time.monotonic() - started, 2),
            "offline_completion": metric,
        }
        print(json.dumps(result))


if __name__ == "__main__":
    main()
