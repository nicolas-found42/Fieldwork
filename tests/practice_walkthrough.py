#!/usr/bin/env python3
"""Open a disposable, offline Practice workspace with fictional documents."""

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app
from desk import Desk
from golden_eval import Snapshot
from vault import Vault

PROCEDURE = "1. Restart the equipment.\n2. Verify that the status light turns green."
TITLE = "Fictional equipment troubleshooting"


def load(desk, body=PROCEDURE):
    adapter = Snapshot(
        "Local folders",
        [
            {
                "source": "Local folders",
                "source_id": "practice-steps",
                "title": TITLE,
                "body": body,
                "folder": "plans",
                "modified_at": "2026-12-05T14:00:00Z",
            }
        ],
    )
    desk.vault = Vault(desk.vault.root, adapters=[adapter], include_fixtures=False)
    with desk.tx(write=True) as db:
        db.execute("delete from vault_sync")
        desk.vault.sync(db, {}, online=True)
        return next(
            row["id"] for row in desk.vault.evidence(db) if row["title"] == TITLE
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument(
        "--simulate-dictation",
        action="store_true",
        help="Return a canned transcript for automated voice correction checks.",
    )
    args = parser.parse_args()

    class WalkthroughDesk(Desk):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            load(self)

    app.Desk = WalkthroughDesk
    app.network_route_available = lambda: False
    description = "Fictional documents. This walkthrough uses typed answers."
    if args.simulate_dictation:
        app.voice.available = lambda: True

        def transcribe(audio, mime, **_):
            if mime != "audio/wav" or not audio.startswith(b"RIFF"):
                raise ValueError("The simulated transcriber expects WAV audio.")
            return "I would reboot the generator."

        app.voice.transcribe = transcribe
        description = "Fictional documents. Dictation uses a simulated transcript."
    else:
        app.voice.available = lambda: False
    print(description, flush=True)
    with tempfile.TemporaryDirectory(prefix="fieldwork-practice-") as temp:
        app.serve(
            Path(temp),
            args.port,
            "recorded",
            {"label": TITLE, "description": description},
        )


if __name__ == "__main__":
    main()
