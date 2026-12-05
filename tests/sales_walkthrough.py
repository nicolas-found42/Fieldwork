"""Open a disposable fictional Sales & Market workspace in a local browser."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app
from desk import Desk
from scenarios import CASES, source_records


def main():
    with TemporaryDirectory(prefix="fieldwork-sales-") as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        sources = root / "fictional-notes"
        workspace.mkdir()
        sources.mkdir()
        records = source_records(dict.fromkeys(CASES, 0))
        for record in records:
            if record["org"] != CASES["fenwick"]["org"]:
                continue
            metadata = "\n".join(
                f"{key}: {record[key]}" for key in ("org", "person", "email")
            )
            (sources / f"{record['id']}.md").write_text(
                f"---\n{metadata}\n---\n# {record['title']}\n\n{record['body']}\n",
                encoding="utf-8",
            )
        desk = Desk(workspace, mode="workspace")
        desk.action(
            "configure_connection",
            {"source": "Local folders", "options": {"paths": [str(sources)]}},
        )
        desk.sync_workspace(False)
        print(
            "Open Sales & Market, select Fenwick Supply, and start a session. "
            "Choose Account brief, then Run request. Visit Vault, return to the "
            "session, and open the brief in the Review queue to inspect a citation. "
            "Press Control–C in Terminal to discard the fictional workspace.",
            flush=True,
        )
        with patch.object(app, "network_route_available", return_value=False):
            app.serve(
                workspace,
                0,
                "recorded",
                {"label": "Fictional workspace", "description": "Discarded when stopped."},
            )


if __name__ == "__main__":
    main()
