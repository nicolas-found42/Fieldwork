"""Exercise Fieldwork's offline follow-up workflow and score independent edits."""

import argparse
import fcntl
import ipaddress
import json
import os
import random
import re
import socket
import statistics
import tempfile
from contextlib import ExitStack, contextmanager
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import Path
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

from desk import ACTIVE, Desk
from evaluation import email_body, word_edits
from local_writer import installed_local_model, local_json

ROOT = Path(__file__).resolve().parent
RUNTIME_MODULES = (
    "desk.py",
    "evaluation.py",
    "followup_eval.py",
    "followup_edit.py",
    "followup_writer.py",
    "followup_fallback.py",
    "harness.py",
    "harness_checkpoint.py",
    "judgments.py",
    "local_writer.py",
    "narrative_prose.py",
    "outputs.py",
    "renders.py",
    "scenarios.py",
    "vault.py",
    "vault_index.py",
    "vault_sources.py",
)
VISIBLE_FIELDS = ("id", "org", "contact", "email", "prompt")
METRIC_VERSION = 1
OLLAMA = ("127.0.0.1", 11434)
THRESHOLD = 0.20
INDIVIDUAL_PASS_RATE = 0.80
REQUIRED_EDITORS = 2


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def fingerprint(value):
    return sha256(canonical(value)).hexdigest()


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data, *, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="wb", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(canonical(data) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
            if replace:
                os.replace(temporary, path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def load_cases(path):
    cases = load_json(path)
    if not isinstance(cases, list) or not cases:
        raise ValueError("The cohort must be a nonempty JSON array.")
    unique_ids, unique_accounts = set(), set()
    for case in cases:
        if not isinstance(case, dict) or not all(
            nonempty(case.get(key)) for key in (*VISIBLE_FIELDS, "reference")
        ):
            raise ValueError(
                "Each case requires an ID, account, recipient, prompt and reference body."
            )
        identity, account = case["id"], case["org"].strip().casefold()
        if identity in unique_ids or account in unique_accounts:
            raise ValueError("Each case must have a distinct ID and organization.")
        unique_ids.add(identity)
        unique_accounts.add(account)
        records = case.get("records")
        if (
            not isinstance(records, list)
            or not records
            or any(
                not isinstance(record, dict)
                or not all(
                    nonempty(record.get(key)) for key in ("source", "title", "body")
                )
                for record in records
            )
        ):
            raise ValueError(
                f"{identity}: Supply at least one source record with title and body."
            )
        for key in ("must_cover", "must_avoid"):
            value = case.get(key)
            if not isinstance(value, list) or any(
                not nonempty(entry) for entry in value
            ):
                raise ValueError(
                    f"{identity}: {key} must be an array of concrete criteria."
                )
    return cases


def visible_case(case):
    """Only these values may reach the app or a blinded reviewer."""
    records = []
    for original in case["records"]:
        record = {key: original[key] for key in ("source", "title", "body")}
        for key in ("deal", "source_id"):
            if nonempty(original.get(key)):
                record[key] = original[key]
        records.append(record)
    return {
        **{key: case[key] for key in VISIBLE_FIELDS},
        "records": records,
    }


def runtime_fingerprint():
    files = [ROOT / item for item in RUNTIME_MODULES]
    files.extend((ROOT / "fixtures").glob("*.json"))
    return fingerprint(
        {
            str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
            for path in files
            if path.is_file()
        }
    )


@contextmanager
def only_model_socket(allow_loopback):
    """Deny DNS and external sockets in the evaluator process."""
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
    getaddrinfo = socket.getaddrinfo

    def allowed(address):
        return allow_loopback and isinstance(address, tuple) and address == OLLAMA

    def checked(original):
        def operation(sock, address):
            if not allowed(address):
                raise PermissionError(
                    "Evaluation permits only an explicitly enabled loopback Ollama connection."
                )
            return original(sock, address)

        return operation

    def numeric_resolution(host, port, *args, **options):
        if not allowed((host, port)):
            raise PermissionError(
                "Network name resolution is disabled during evaluation."
            )
        # Ollama uses a numeric IPv4 address. Reject indirect hostname resolution.
        ipaddress.IPv4Address(host)
        return getaddrinfo(host, port, *args, **options)

    with ExitStack() as stack:
        for name, operation in (
            ("connect", checked(connect)),
            ("connect_ex", checked(connect_ex)),
        ):
            stack.enter_context(patch.object(socket.socket, name, operation))
        stack.enter_context(
            patch.object(
                socket.socket,
                "sendto",
                side_effect=PermissionError(
                    "Datagrams are disabled during evaluation."
                ),
            )
        )
        stack.enter_context(patch.object(socket, "getaddrinfo", numeric_resolution))
        yield


def model_inventory(allow_loopback):
    if not allow_loopback:
        return {}
    with only_model_socket(True):
        try:
            response = local_json("http://127.0.0.1:11434/api/tags", monotonic() + 4)
        except (OSError, ValueError, TypeError):
            return {}
    return {
        row["name"]: row["digest"]
        for row in response.get("models", [])
        if installed_local_model(row)
        and nonempty(row.get("name"))
        and nonempty(row.get("digest"))
    }


def configured_model(settings, directory):
    model, budget_seconds = settings["model"], settings["budget_seconds"]
    config = {}
    if model:
        config["roles"] = {"writer": f"ollama:{model}"}
    if strategy := settings.get("strategy"):
        config["followup_strategy"] = strategy
    if budget_seconds is not None:
        config["budgets"] = {"email": {"seconds": budget_seconds}}
    if settings["installed_model_digests"]:
        config["model_digests"] = settings["installed_model_digests"]
    if config:
        (directory / "harness.json").write_bytes(canonical(config))


def imported_account(desk, case):
    identity = None
    for index, record in enumerate(case["records"]):
        staged = desk.action(
            "add_source",
            {
                **record,
                "org": case["org"],
                "person": case["contact"],
                "email": case["email"],
                "source_id": record.get("source_id") or f"{case['id']}-record-{index}",
            },
        )
        identity = staged["response"]["account"]
        if identity in staged["accounts"] or staged["online"]:
            raise ValueError(
                "An offline staging operation unexpectedly indexed an account."
            )
    connected = desk.action("connection", {"online": True})
    account = connected["accounts"].get(identity)
    if (
        not account
        or account["org"] != case["org"]
        or account["email"] != case["email"]
    ):
        raise ValueError("The simulated sync did not load the expected recipient.")
    return identity, account


def exported_email(desk, job):
    _, _, contents = desk.export(job["id"], "md")
    header, separator, rest = contents.decode("utf-8").partition("\n\n")
    if not separator or not header.startswith("To: "):
        raise ValueError("The draft export is missing the email envelope.")
    if job["output"]["source_ids"]:
        rest, separator, _ = rest.rpartition("\n\n## Sources\n\n")
        if not separator:
            raise ValueError("The draft export is missing its source appendix.")
    return rest.strip()


def generate_case(case, settings):
    """Import, sync locally, disconnect, then run a normal typed request."""
    started = monotonic()
    base = {"id": case["id"], "stage": "failed", "body": "", "raw_body": ""}
    with tempfile.TemporaryDirectory(prefix="fieldwork-followup-") as temporary:
        directory = Path(temporary)
        configured_model(settings, directory)
        with only_model_socket(settings["allow_loopback"]):
            desk = Desk(directory, writer_mode=settings["writer"])
            identity, account = imported_account(desk, case)
            desk.action("connection", {"online": False})
            desk.action("session", {"active": True})
            before = desk.action(
                "request", {"account": identity, "prompt": case["prompt"]}
            )
            if len(before["jobs"]) != 1 or before["jobs"][0]["kind"] != "email":
                return {
                    **base,
                    "issue": "The planner did not create exactly one email.",
                    "queued_kinds": [job["kind"] for job in before["jobs"]],
                    "seconds": round(monotonic() - started, 4),
                }
            for _ in range(32):
                if not desk.tick():
                    break
            state = desk.state()
            job = state["jobs"][0]
            if state["online"] or state["outbox"]:
                raise ValueError(
                    "The draft workflow changed connectivity or wrote a delivery."
                )
            stage = job["stage"]
            raw_body = job.get("body", "")
            sendable = (
                exported_email(desk, job) if raw_body and stage not in ACTIVE else ""
            )
            return {
                **base,
                "stage": stage,
                "body": sendable,
                "raw_body": raw_body,
                "offline_completed": job.get("offline_completed") is True,
                "recipient_matches": job.get("output", {}).get("to")
                == account["email"],
                "source_ids": job.get("output", {}).get("source_ids", []),
                "retrieved_ids": [record["id"] for record in job.get("pack", [])],
                "issue": job.get("issue"),
                "warnings": job.get("warnings", []),
                "trace": job.get("trace", []),
                "seconds": round(monotonic() - started, 4),
            }


def validate_run(run, cases, *, complete=False):
    if not isinstance(run, dict) or run.get("version") != METRIC_VERSION:
        raise ValueError("Unsupported generation artifact format.")
    if run.get("input_sha256") != fingerprint([visible_case(case) for case in cases]):
        raise ValueError("The generation artifact belongs to a different cohort.")
    if run.get("cases") != [case["id"] for case in cases]:
        raise ValueError("Case IDs do not match the generation artifact.")
    rows = run.get("drafts")
    if not isinstance(rows, list) or len(rows) > len(cases):
        raise ValueError("The generation artifact has an invalid draft list.")
    if complete and len(rows) != len(cases):
        raise ValueError("Finish generating all drafts before review or scoring.")
    for row, case in zip(rows, cases):
        if (
            not isinstance(row, dict)
            or row.get("id") != case["id"]
            or row.get("reader_id") != reader_id(run, case)
        ):
            raise ValueError(
                "The draft artifact contains an unexpected ID or ordering."
            )
        if row.get("sha256") != fingerprint(
            {key: val for key, val in row.items() if key != "sha256"}
        ):
            raise ValueError("A stored draft or its provenance was altered.")


def reader_id(run, case):
    return fingerprint([run["run_id"], case["id"]])[:18]


def generate(args):
    args.run.parent.mkdir(parents=True, exist_ok=True)
    lock_path = args.run.with_name(args.run.name + ".lock")
    with lock_path.open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(
                "Another evaluator owns this generation artifact."
            ) from None
        return generate_locked(args)


def generate_locked(args):
    cases = load_cases(args.cases)
    settings = {
        "writer": args.writer,
        "model": args.model,
        "budget_seconds": args.budget_seconds,
        "allow_loopback": args.allow_loopback
        or args.writer == "local"
        or bool(args.model),
    }
    settings["installed_model_digests"] = model_inventory(settings["allow_loopback"])
    if strategy := getattr(args, "strategy", None):
        settings["strategy"] = strategy
    code = runtime_fingerprint()
    if args.resume:
        run = load_json(args.run)
        validate_run(run, cases)
        if run["settings"] != settings or run["runtime_sha256"] != code:
            raise ValueError(
                "The model settings or application code changed. Start a new run."
            )
    else:
        run = {
            "version": METRIC_VERSION,
            "run_id": uuid4().hex,
            "input_sha256": fingerprint([visible_case(case) for case in cases]),
            "cohort_sha256": fingerprint(cases),
            "runtime_sha256": code,
            "settings": settings,
            "cases": [case["id"] for case in cases],
            "drafts": [],
        }
        write_json(args.run, run)
    for case in cases[len(run["drafts"]) :]:
        if runtime_fingerprint() != code:
            raise ValueError("Application code changed during the run.")
        try:
            result = generate_case(visible_case(case), settings)
        except (ValueError, OSError) as exc:
            result = {
                "id": case["id"],
                "stage": "failed",
                "body": "",
                "raw_body": "",
                "issue": str(exc),
            }
        if runtime_fingerprint() != code:
            raise ValueError(
                "Application code changed during drafting. The last draft was not recorded."
            )
        result["reader_id"] = reader_id(run, case)
        result["sha256"] = fingerprint(result)
        run["drafts"].append(result)
        write_json(args.run, run, replace=True)
        print(
            f"{case['id']} {result['stage']} {result.get('seconds', 0):.2f}s",
            flush=True,
        )
    return int(not all(meaningful(row) for row in run["drafts"]))


def packet(args):
    cases = load_cases(args.cases)
    run = load_json(args.run)
    validate_run(run, cases, complete=True)
    packet_rows = []
    for case, draft in zip(cases, run["drafts"]):
        visible = visible_case(case)
        del visible["id"]
        for record in visible["records"]:
            record.pop("source_id", None)
        packet_rows.append(
            {"id": draft["reader_id"], **visible, "draft_body": draft["body"]}
        )
    random.Random(args.seed).shuffle(packet_rows)
    write_json(args.out, packet_rows)
    return 0


def load_edits(path, expected):
    entries = load_json(path)
    if not isinstance(entries, list) or any(
        not isinstance(item, dict) for item in entries
    ):
        raise ValueError("Reviewer edits must be a JSON array of objects.")
    results = {}
    for row in entries:
        if row.keys() - {"id", "decision", "edited_body", "blocking_issues"}:
            raise ValueError(
                "Reviewer edits contain unknown fields. Exclusions are unavailable."
            )
        identity = row.get("id")
        if (
            not isinstance(identity, str)
            or identity not in expected
            or identity in results
        ):
            raise ValueError(
                "Reviewer edits contain an unknown or duplicate opaque draft ID."
            )
        if row.get("decision") not in ("accept", "reject"):
            raise ValueError(f"{identity}: Reviewer decision must be accept or reject.")
        problems = row.get("blocking_issues", [])
        if not isinstance(problems, list) or any(
            not nonempty(item) for item in problems
        ):
            raise ValueError(
                f"{identity}: Blocking issues must be an array of descriptions."
            )
        if row["decision"] == "accept" and (
            problems or not nonempty(row.get("edited_body"))
        ):
            raise ValueError(
                f"{identity}: Accepted drafts need an edited body and no unresolved blockers."
            )
        results[identity] = row
    return {"sha256": fingerprint(entries), "edits": results}


def load_audit(path, run, expected):
    audit = load_json(path)
    if not isinstance(audit, dict) or set(audit) != {
        "run_id",
        "cohort_sha256",
        "results",
    }:
        raise ValueError(
            "The factual audit must contain run_id, cohort_sha256, and results."
        )
    if (
        audit["run_id"] != run["run_id"]
        or audit["cohort_sha256"] != run["cohort_sha256"]
    ):
        raise ValueError("The factual audit belongs to a different run or cohort.")
    entries = audit["results"]
    if not isinstance(entries, list) or any(
        not isinstance(row, dict) for row in entries
    ):
        raise ValueError("Factual audit results must be a JSON array of objects.")
    results = {}
    for row in entries:
        if set(row) != {"reader_id", "missing_required", "material_unsupported"}:
            raise ValueError(
                "Each factual audit result needs reader_id and both findings arrays."
            )
        identity = row["reader_id"]
        if (
            not isinstance(identity, str)
            or identity not in expected
            or identity in results
        ):
            raise ValueError(
                "The factual audit contains an unknown or duplicate opaque draft ID."
            )
        for field in ("missing_required", "material_unsupported"):
            values = row[field]
            if not isinstance(values, list) or any(
                not nonempty(item) for item in values
            ):
                raise ValueError(f"{identity}: {field} must be an array of findings.")
        results[identity] = row
    return {"sha256": fingerprint(audit), "results": results}


def audit_summary(audit, total):
    results = audit["results"].values() if audit else ()
    audited = len(results)
    missing = sum(bool(row["missing_required"]) for row in results)
    unsupported = sum(bool(row["material_unsupported"]) for row in results)
    status = (
        "fail"
        if missing or unsupported
        else "pass"
        if audited == total
        else "unmeasured"
    )
    return {
        "sha256": audit["sha256"] if audit else None,
        "status": status,
        "audited": audited,
        "expected": total,
        "unaudited": total - audited,
        "cases_with_missing_required": missing,
        "cases_with_material_unsupported": unsupported,
    }


def meaningful(draft):
    return (
        draft["stage"] == "ready"
        and draft.get("offline_completed") is True
        and draft.get("recipient_matches") is True
        and bool(draft.get("source_ids"))
        and nonempty(draft.get("body"))
        and len(re.findall(r"\w+", draft["body"])) >= 12
    )


def comparison(original, edited):
    counts = word_edits(original, edited)
    return {
        **counts,
        "rate": counts["distance"] / counts["draft_words"]
        if counts["draft_words"]
        else None,
    }


def sequence_difference(original, edited):
    return 1 - SequenceMatcher(None, original.split(), edited.split()).ratio()


def reader_result(draft, outcome):
    if not outcome:
        return {"decision": "missing", "edit": None, "blocking_issues": []}
    measurement = (
        comparison(draft["body"], email_body(outcome["edited_body"]))
        if meaningful(draft) and nonempty(outcome.get("edited_body"))
        else None
    )
    return {
        "decision": outcome["decision"],
        "edit": measurement,
        "blocking_issues": outcome.get("blocking_issues", []),
    }


def summarize(items, total):
    comparable = [item for item in items if item and item["rate"] is not None]
    counts = {
        key: sum(item[key] for item in comparable)
        for key in (
            "distance",
            "draft_words",
            "edited_words",
            "substitutions",
            "insertions",
            "deletions",
        )
    }
    light = sum(item["rate"] < THRESHOLD for item in comparable)
    return {
        **counts,
        "compared": len(comparable),
        "expected": total,
        "micro_rate": counts["distance"] / counts["draft_words"]
        if comparable
        else None,
        "macro_rate": statistics.mean(item["rate"] for item in comparable)
        if comparable
        else None,
        "under_20_percent": light,
        "under_20_percent_share": light / total,
    }


def reader_summary(outcomes, total):
    metrics = summarize([row["edit"] for row in outcomes], total)
    accepted = sum(row["decision"] == "accept" for row in outcomes)
    rejected = sum(row["decision"] == "reject" for row in outcomes)
    unrated = total - accepted - rejected
    passed = (
        accepted == total
        and metrics["compared"] == total
        and metrics["micro_rate"] < THRESHOLD
        and metrics["macro_rate"] < THRESHOLD
        and metrics["under_20_percent_share"] >= INDIVIDUAL_PASS_RATE
    )
    # Missing evaluations cannot undo an explicit rejection or move a score
    # over a threshold that even perfect remaining edits could not reach.
    possible_light = (metrics["under_20_percent"] + unrated) / total
    minimum_macro = (metrics["macro_rate"] or 0.0) * metrics["compared"] / total
    cannot_pass = (
        rejected
        or not unrated
        or possible_light < INDIVIDUAL_PASS_RATE
        or minimum_macro >= THRESHOLD
    )
    status = "pass" if passed else "fail" if cannot_pass else "unmeasured"
    return {
        **metrics,
        "accepted": accepted,
        "rejected": rejected,
        "unrated": unrated,
        "passed": passed,
        "status": status,
    }


def editorial_status(reviews):
    if any(review["status"] == "fail" for review in reviews):
        return "fail"
    if len(reviews) >= REQUIRED_EDITORS and all(
        review["status"] == "pass" for review in reviews
    ):
        return "pass"
    return "unmeasured"


def qualification(ready, total, editorial, audit):
    if ready != total or "fail" in (editorial, audit):
        return "fail"
    return "pass" if editorial == audit == "pass" else "unmeasured"


def score(args):
    cases = load_cases(args.cases)
    run = load_json(args.run)
    validate_run(run, cases, complete=True)
    if run["cohort_sha256"] != fingerprint(cases):
        raise ValueError("References or rubrics changed after generation began.")
    expected = {draft["reader_id"] for draft in run["drafts"]}
    files = args.edits or []
    if len({path.resolve() for path in files}) != len(files):
        raise ValueError("Supply each independent reader file only once.")
    readers = [load_edits(path, expected) for path in files]
    audit_file = getattr(args, "audit", None)
    if audit_file and audit_file.resolve() in {path.resolve() for path in files}:
        raise ValueError("Use a separate factual audit file.")
    audit = load_audit(audit_file, run, expected) if audit_file else None
    audit_results = audit["results"] if audit else {}
    rows = []
    for case, draft in zip(cases, run["drafts"]):
        target = email_body(case["reference"])
        row = {
            "id": case["id"],
            "reader_id": draft["reader_id"],
            "stage": draft["stage"],
            "issue": draft.get("issue"),
            "meaningful_offline_draft": meaningful(draft),
            "seconds": draft.get("seconds"),
            "audit": audit_results.get(draft["reader_id"]),
            "readers": [
                reader_result(draft, reader["edits"].get(draft["reader_id"]))
                for reader in readers
            ],
        }
        if row["meaningful_offline_draft"]:
            row.update(reference_proxy=comparison(draft["body"], target))
            if args.legacy:
                row.update(
                    legacy_raw_sequence_difference=sequence_difference(
                        draft["raw_body"], case["reference"]
                    ),
                    clean_body_sequence_difference=sequence_difference(
                        draft["body"], target
                    ),
                )
        rows.append(row)
    quality = [
        {
            "sha256": reader["sha256"],
            **reader_summary([row["readers"][index] for row in rows], len(cases)),
        }
        for index, reader in enumerate(readers)
    ]
    ready = sum(row["meaningful_offline_draft"] for row in rows)
    editorial = editorial_status(quality)
    audited = audit_summary(audit, len(cases))
    result = {
        "version": METRIC_VERSION,
        "run_id": run["run_id"],
        "runtime_sha256": run["runtime_sha256"],
        "cohort_sha256": run["cohort_sha256"],
        "settings": run["settings"],
        "ready": ready,
        "expected": len(cases),
        "threshold": THRESHOLD,
        "individual_pass_rate_required": INDIVIDUAL_PASS_RATE,
        "reference_proxy": summarize(
            [row.get("reference_proxy") for row in rows], len(cases)
        ),
        "required_editors": REQUIRED_EDITORS,
        "editorial_status": editorial,
        "audit_status": audited["status"],
        "independent_review": quality,
        "factual_audit": audited,
        "gate": qualification(ready, len(cases), editorial, audited["status"]),
        "cases": rows,
    }
    write_json(args.out, result)
    print(
        json.dumps(
            {key: val for key, val in result.items() if key != "cases"}, indent=2
        )
    )
    return int(result["gate"] == "fail")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    build = commands.add_parser(
        "generate", help="Draft a cohort via the normal offline workflow."
    )
    build.add_argument(
        "--writer", choices=("recorded", "local", "auto"), default="recorded"
    )
    build.add_argument(
        "--model", help="Choose an installed Ollama writer by exact tag."
    )
    build.add_argument(
        "--strategy",
        choices=("direct", "points"),
        help="Select how the local writer composes follow-ups.",
    )
    build.add_argument(
        "--budget-seconds", type=int, choices=range(1, 91), metavar="1..90"
    )
    build.add_argument(
        "--allow-loopback",
        action="store_true",
        help="Allow the installed loopback model in auto mode.",
    )
    build.add_argument("--resume", action="store_true")
    build.set_defaults(command=generate)
    blind = commands.add_parser(
        "packet", help="Create shuffled reviewer packets without reference drafts."
    )
    blind.add_argument("--seed", type=int, default=42)
    blind.add_argument("--out", type=Path, required=True)
    blind.set_defaults(command=packet)
    assess = commands.add_parser(
        "score",
        help="Score frozen drafts and qualify with two independent editors and a factual audit.",
        epilog="The JSON gate is pass, fail, or unmeasured. Unmeasured scores are available for development.",
    )
    assess.add_argument("--out", type=Path, required=True)
    assess.add_argument(
        "--edits",
        type=Path,
        action="append",
        help="Supply a blinded editor's file. At least two independently authored files are needed to pass.",
    )
    assess.add_argument(
        "--audit",
        type=Path,
        help="Supply a separate blinded factual audit matching the run and cohort IDs.",
    )
    assess.add_argument(
        "--legacy",
        action="store_true",
        help="Also report the original raw SequenceMatcher comparison.",
    )
    assess.set_defaults(command=score)
    for command in (build, blind, assess):
        command.add_argument("--cases", type=Path, required=True)
        command.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    try:
        return args.command(args)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Evaluation error. {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
