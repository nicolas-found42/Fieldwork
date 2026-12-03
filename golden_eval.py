"""Run a local golden cohort through the real Desk workspace and score private reviews."""

import argparse
import json
import random
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from uuid import uuid4

from desk import Desk
from evaluation import LIGHT_EDIT_THRESHOLD, email_body, fraction, metric_target
from followup_eval import (
    audit_summary,
    canonical,
    comparison,
    fingerprint,
    load_audit,
    load_json,
    model_inventory,
    nonempty,
    only_model_socket,
    write_json,
)
from outputs import MAILBOX, OUTPUTS
from vault import FOLDERS, ROUTABLE_FOLDERS, SOURCE_FOLDERS, Vault
from vault_sources import SOURCE_NAMES, Pull

VERSION = 1
CAPTURED_ORIGIN = "approved_workspace"
VISIBLE_FIELDS = ("org", "contact", "email", "prompt", "kind", "records")
RECORD_FIELDS = (
    "source",
    "folder",
    "title",
    "body",
    "deal",
    "source_id",
    "meeting_date",
    "event_date",
    "modified_at",
    "visibility",
    "audience",
)
CAPTURE_FIELDS = (
    "account",
    "task_prompt",
    "instruction",
    "concise",
    "deal",
    "topic",
    "approved_at",
)
AUTHORITIES = ("provider", "human", "derived", "generated")


def load_cohort(path):
    return validate_cohort(load_json(path))


def validate_cohort(cohort):
    if (
        not isinstance(cohort, dict)
        or set(cohort) != {"origin", "cases"}
        or cohort["origin"] not in ("customer", "synthetic", CAPTURED_ORIGIN)
        or not isinstance(cohort["cases"], list)
        or not cohort["cases"]
    ):
        raise ValueError(
            "Provide a supported corpus origin and a nonempty cases array."
        )
    ids = set()
    for case in cohort["cases"]:
        if not isinstance(case, dict) or not all(
            nonempty(case.get(field))
            for field in ("id", "kind", "prompt", "org", "reference")
        ):
            raise ValueError(
                "Each case needs an ID, output kind, request, organization and reference."
            )
        if case["id"] in ids or case["kind"] not in OUTPUTS:
            raise ValueError("Each case needs a unique ID and a supported output kind.")
        ids.add(case["id"])
        if case["kind"] == "email" and not (
            nonempty(case.get("contact"))
            and isinstance(case.get("email"), str)
            and MAILBOX.fullmatch(case["email"])
        ):
            raise ValueError("An email case needs its recipient name and address.")
        if any(
            field in case and not isinstance(case[field], str)
            for field in ("contact", "email")
        ):
            raise ValueError("Recipient metadata must be text.")
        for key in ("must_cover", "must_avoid"):
            values = case.get(key)
            if not isinstance(values, list) or any(
                not nonempty(item) for item in values
            ):
                raise ValueError(f"Provide a {key} list for every case.")
        records = case.get("records")
        if not isinstance(records, list) or not records:
            raise ValueError("Provide at least one prior source record for every case.")
        if cohort["origin"] == CAPTURED_ORIGIN:
            validate_captured_case(case)
            continue
        provider_ids = set()
        for record in records:
            if not isinstance(record, dict) or not all(
                nonempty(record.get(field)) for field in ("source", "title", "body")
            ):
                raise ValueError("Each source record needs a provider, title and body.")
            if record["source"] not in SOURCE_NAMES:
                raise ValueError("A source record names an unsupported provider.")
            if "folder" in record and (
                not isinstance(record["folder"], str)
                or record["folder"] not in ROUTABLE_FOLDERS
            ):
                raise ValueError("A source record names an unsupported vault folder.")
            for field in RECORD_FIELDS[4:]:
                if field in record and (
                    not isinstance(record[field], str) or len(record[field]) > 512
                ):
                    raise ValueError("A source record has invalid optional metadata.")
            if provider_id := record.get("source_id"):
                identity = (record["source"], provider_id)
                if identity in provider_ids:
                    raise ValueError(
                        "A case includes repeated versions of one source record."
                    )
                provider_ids.add(identity)
    return cohort


def validate_captured_case(case):
    if (
        not all(
            nonempty(case.get(field))
            for field in ("account", "task_prompt", "approved_at")
        )
        or any(
            not isinstance(case.get(field), str)
            for field in ("instruction", "deal", "topic")
        )
        or type(case.get("concise")) is not bool
        or len(case["records"]) > 8
    ):
        raise ValueError("Captured case has incomplete job metadata.")
    ids = set()
    for record in case["records"]:
        if (
            not isinstance(record, dict)
            or not all(
                nonempty(record.get(field))
                for field in ("id", "source", "title", "body")
            )
            or record.get("folder") not in FOLDERS[:-1]
            or record.get("authority") not in AUTHORITIES
            or record.get("folder") == "sessions"
            and record.get("note_kind") != "decision"
            or record.get("folder") == "outputs"
            and record.get("approval") != "approved"
            or (
                "accounts" in record
                and (
                    not isinstance(record["accounts"], list)
                    or not all(nonempty(name) for name in record["accounts"])
                )
            )
            or record.get("account") not in (case["account"], "all")
            and case["account"] not in record.get("accounts", ())
            or record["id"] in ids
        ):
            raise ValueError(
                "Captured case has duplicate, unscoped, or incomplete evidence."
            )
        ids.add(record["id"])


def approved_case(identity, account, kind, data):
    if not isinstance(data, dict) or data.get("legacy") is not False:
        return "legacy_or_invalid", None
    profile = data.get("profile")
    if not isinstance(profile, dict) or not nonempty(profile.get("org")):
        return "missing_account", None
    pack = data.get("pack")
    if not isinstance(pack, list) or not pack:
        return "missing_source_pack", None
    trace = data.get("trace")
    approval = (
        next(
            (
                event.get("time")
                for event in reversed(trace or [])
                if isinstance(event, dict) and event.get("stage") == "approve"
            ),
            None,
        )
        if isinstance(trace, list)
        else None
    )
    if not nonempty(approval) or not nonempty(data.get("body")):
        return "missing_approved_copy", None
    address = profile.get("email") or ""
    if kind == "email":
        approved = data.get("approved_output")
        if (
            not isinstance(approved, dict)
            or not nonempty(approved.get("to"))
            or not isinstance(address, str)
            or approved["to"].casefold() != address.casefold()
        ):
            return "unconfirmed_recipient", None
    case = {
        "id": identity,
        "account": account,
        "kind": kind,
        "org": profile["org"],
        "contact": profile.get("person") or "",
        "email": address,
        "deal": profile.get("deal") or "",
        "topic": profile.get("topic") or "",
        "prompt": data.get("prompt"),
        "task_prompt": data.get("task_prompt") or data.get("prompt"),
        "instruction": data.get("instruction") or "",
        "concise": data.get("concise", False),
        "approved_at": approval,
        "records": pack,
        "reference": data["body"],
        "must_cover": [],
        "must_avoid": [],
    }
    try:
        validate_cohort({"origin": CAPTURED_ORIGIN, "cases": [case]})
    except ValueError:
        return "unsafe_or_incomplete_replay", None
    return None, case


def capture_workspace_cohort(db):
    """Read approved immutable job artifacts without looking up newer source content."""
    setting = db.execute(
        "select value from settings where key='workspace_mode'"
    ).fetchone()
    if not setting or setting[0] != '"workspace"':
        raise ValueError("Use a personal Fieldwork workspace to capture approved jobs.")
    cases = []
    reasons = Counter()
    for identity, account, kind, raw in db.execute(
        "select id,account,kind,data from jobs where stage='approved' order by created,id"
    ):
        try:
            data = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            reasons["legacy_or_invalid"] += 1
            continue
        reason, case = approved_case(identity, account, kind, data)
        if reason:
            reasons[reason] += 1
        else:
            cases.append(case)
    return {"origin": CAPTURED_ORIGIN, "cases": cases}, dict(reasons)


def save_workspace_cohort(db, vault_root):
    cohort, reasons = capture_workspace_cohort(db)
    if not cohort["cases"]:
        detail = ", ".join(
            f"{reason.replace('_', ' ')} ({count})"
            for reason, count in sorted(reasons.items())
        )
        raise ValueError(
            "No approved jobs are ready to replay."
            + (f" Skipped {detail}." if detail else "")
        )
    root = Path(vault_root).resolve(strict=True)
    destination = root / "_system" / "evaluations"
    if destination.resolve() != destination:
        raise ValueError("The evaluation directory must be inside the local vault.")
    destination.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = destination / f"review-set-v{VERSION}-{stamp}-{uuid4().hex}.json"
    write_json(target, cohort)
    return {
        "filename": target.name,
        "note_path": target.relative_to(root).as_posix(),
        "captured": len(cohort["cases"]),
        "skipped": sum(reasons.values()),
        "reasons": reasons,
        "sha256": fingerprint(cohort),
    }


def capture(args):
    workspace = args.workspace.resolve(strict=True)
    database = (workspace / "desk.sqlite3").as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(database, uri=True)) as db, db:
            db.execute("begin")
            result = save_workspace_cohort(db, workspace / "vault")
    except sqlite3.Error:
        raise ValueError(
            "Open the mounted Fieldwork workspace and select its directory."
        ) from None
    print(json.dumps(result, indent=2))
    return 0


def visible(case, *, captured=False):
    fields = {key: case.get(key, "") for key in VISIBLE_FIELDS if key != "records"}
    if captured:
        return {
            **fields,
            **{key: case[key] for key in CAPTURE_FIELDS},
            "records": case["records"],
        }
    fields["records"] = [
        {key: record[key] for key in RECORD_FIELDS if key in record}
        for record in case["records"]
    ]
    return fields


@dataclass(frozen=True)
class Snapshot:
    name: str
    changes: list
    simulated = False

    def pull(self, remote, cursor):
        return Pull([] if cursor else self.changes, {"snapshot_loaded": True})


def import_snapshot(desk, records, org, contact, email):
    groups = defaultdict(list)
    for index, record in enumerate(records):
        provider = record["source"]
        groups[provider].append(
            {
                **record,
                "folder": record.get("folder", SOURCE_FOLDERS.get(provider, "docs")),
                "source_id": record.get("source_id") or f"snapshot-{index}",
                "org": org,
                "person": contact,
                "email": email,
            }
        )
    adapters = [Snapshot(provider, changes) for provider, changes in groups.items()]
    desk.vault = Vault(desk.vault.root, adapters=adapters, include_fixtures=False)
    with desk.tx(write=True) as db:
        count = desk.vault.sync(db, {}, online=True)
        if not count:
            raise ValueError("The snapshot contained no usable source records.")
        accounts = desk.vault.accounts(db)
    matches = [key for key, profile in accounts.items() if profile.get("org") == org]
    if len(matches) != 1:
        raise ValueError("The snapshot did not resolve to one target organization.")
    return matches[0]


def seed_replay_profile(desk, case):
    profile = {
        "org": case["org"],
        "person": case["contact"],
        "email": case["email"],
        "deal": case["deal"],
        "topic": case["topic"],
    }
    contacts = (
        [{"person": case["contact"], "email": case["email"]}] if case["contact"] else []
    )
    with desk.tx(write=True) as db:
        db.execute(
            "insert into vault_accounts values (?,?)",
            (case["account"], json.dumps({**profile, "contacts": contacts})),
        )
    return profile


def install_captured_pack(desk, identity, case, profile):
    # Start at drafting because these approved references preserve the exact
    # bounded evidence used by that job rather than an entire historical vault.
    with desk.tx(write=True) as db:
        job = desk.job(db, identity)
        data = json.loads(job["data"])
        data.update(
            pack=case["records"],
            profile=profile,
            prompt=case["prompt"],
            task_prompt=case["task_prompt"],
            instruction=case["instruction"],
            concise=case["concise"],
        )
        data["trace"].append(
            {
                "stage": "captured approval pack",
                "source_ids": [record["id"] for record in case["records"]],
            }
        )
        db.execute(
            "update jobs set stage='drafting',data=? where id=?",
            (json.dumps(data), identity),
        )


def run_case(case, *, scratch, config, writer, captured=False):
    started = monotonic()
    with tempfile.TemporaryDirectory(
        prefix="fieldwork-golden-", dir=scratch
    ) as directory:
        if config is not None:
            (Path(directory) / "harness.json").write_bytes(canonical(config))
        with only_model_socket(writer == "auto"):
            desk = Desk(directory, writer_mode=writer, mode="workspace")
            if captured:
                profile = seed_replay_profile(desk, case)
                account, prompt = case["account"], case["task_prompt"]
            else:
                account = import_snapshot(
                    desk, case["records"], case["org"], case["contact"], case["email"]
                )
                prompt = case["prompt"]
            desk.action("connection", {"online": False})
            desk.action("session", {"active": True})
            queued = desk.action("request", {"account": account, "prompt": prompt})[
                "jobs"
            ]
            if len(queued) != 1 or queued[0]["kind"] != case["kind"]:
                return {
                    "stage": "failed",
                    "issue": "Planner did not queue exactly one job of the requested kind.",
                    "queued_kinds": [job["kind"] for job in queued],
                }
            if captured:
                install_captured_pack(desk, queued[0]["id"], case, profile)
            for _ in range(160):
                if not desk.tick():
                    break
            state = desk.state()
            if state["online"] or state["outbox"]:
                raise ValueError(
                    "The offline run changed connectivity or queued delivery."
                )
            job = state["jobs"][0]
            outcome = {
                "stage": job["stage"],
                "offline_completed": job.get("offline_completed") is True,
                "issue": job.get("issue"),
                "warnings": job.get("warnings", []),
                "seconds": round(monotonic() - started, 4),
                "source_ids": job["output"]["source_ids"],
                "trace": job.get("trace", []),
                "formats": [],
            }
            if job["stage"] != "ready" or not nonempty(job.get("body")):
                return outcome
            output = job["output"]
            for format in output["formats"]:
                _, mime, data = desk.export(job["id"], format)
                outcome["formats"].append(
                    {"format": format, "mime": mime, "bytes": len(data)}
                )
            outcome["body"] = email_body(job["body"])
            outcome["preview"] = {
                key: output[key]
                for key in ("to", "cc", "subject", "notes", "tasks", "slides")
                if key in output
            }
            if (
                case["kind"] == "email"
                and output.get("to", "").casefold() != case["email"].casefold()
            ):
                outcome.update(
                    stage="failed",
                    issue="The draft envelope chose the wrong recipient.",
                )
            return outcome


def source_fingerprint():
    return fingerprint(
        {
            path.name: fingerprint(path.read_text(encoding="utf-8"))
            for path in sorted(Path(__file__).resolve().parent.glob("*.py"))
        }
    )


def generate(args):
    cohort = load_cohort(args.cohort)
    captured = cohort["origin"] == CAPTURED_ORIGIN
    config = load_json(args.config) if args.config else None
    if config is not None and not isinstance(config, dict):
        raise ValueError("The harness config must be an object.")
    source = source_fingerprint()
    inventory = model_inventory(args.writer == "auto")
    run = {
        "version": VERSION,
        "run_id": uuid4().hex,
        "cohort_sha256": fingerprint(cohort),
        "runtime_sha256": source,
        "model_digests": inventory,
        "config_sha256": fingerprint(config),
        "writer": args.writer,
        "scope": "captured_pack" if captured else "source_snapshot",
        "rows": [],
    }
    write_json(args.run, run)
    for case in cohort["cases"]:
        try:
            result = run_case(
                visible(case, captured=captured),
                scratch=args.scratch,
                config=config,
                writer=args.writer,
                captured=captured,
            )
        except (ValueError, OSError) as exc:
            result = {"stage": "failed", "issue": str(exc)}
        if source_fingerprint() != source:
            raise ValueError(
                "The application changed during the run. Start a fresh evaluation."
            )
        row = {
            "id": case["id"],
            "reader_id": fingerprint([run["run_id"], case["id"]])[:18],
            **result,
        }
        run["rows"].append({**row, "sha256": fingerprint(row)})
        write_json(args.run, run, replace=True)
    return int(not all(complete(row) for row in run["rows"]))


def completed_run(args):
    cohort = load_cohort(args.cohort)
    run = load_json(args.run)
    if run.get("version") != VERSION or run.get("cohort_sha256") != fingerprint(cohort):
        raise ValueError(
            "The generation artifact belongs to a different frozen cohort."
        )
    scope = (
        "captured_pack" if cohort["origin"] == CAPTURED_ORIGIN else "source_snapshot"
    )
    if run.get("scope", "source_snapshot") != scope:
        raise ValueError("The generation artifact has a different evidence scope.")
    if [row["id"] for row in run["rows"]] != [case["id"] for case in cohort["cases"]]:
        raise ValueError("The generation artifact does not include the full cohort.")
    for row in run["rows"]:
        if (
            fingerprint({key: value for key, value in row.items() if key != "sha256"})
            != row["sha256"]
        ):
            raise ValueError("A stored draft or its trace was altered.")
    return cohort, run


def packet(args):
    cohort, run = completed_run(args)
    rows = []
    for case, row in zip(cohort["cases"], run["rows"]):
        record = visible(case)
        for source in record["records"]:
            source.pop("source_id", None)
        rows.append(
            {
                **record,
                "id": row["reader_id"],
                "draft_body": row.get("body", ""),
                "output_preview": row.get("preview", {}),
            }
        )
    random.Random(args.seed).shuffle(rows)
    write_json(args.out, rows)
    return 0


def complete(row):
    return bool(
        row.get("stage") == "ready"
        and row.get("offline_completed") is True
        and nonempty(row.get("body"))
        and row.get("source_ids")
        and row.get("formats")
    )


def load_review(path, run):
    receipt = load_json(path)
    allowed = {row["reader_id"] for row in run["rows"]}
    if (
        not isinstance(receipt, dict)
        or receipt.get("run_id") != run["run_id"]
        or receipt.get("cohort_sha256") != run["cohort_sha256"]
        or receipt.get("reviewer_role") not in ("customer", "development")
        or not isinstance(receipt.get("results"), list)
    ):
        raise ValueError(
            "Provide a customer or development review for this frozen run."
        )
    reviewed = {}
    for row in receipt["results"]:
        if not isinstance(row, dict) or row.keys() - {
            "id",
            "decision",
            "edited_body",
            "context_complete",
        }:
            raise ValueError("A review row includes an unsupported field.")
        identity = row.get("id")
        if (
            not isinstance(identity, str)
            or identity not in allowed
            or identity in reviewed
        ):
            raise ValueError("The reviewer returned an unknown or repeated draft ID.")
        if row.get("decision") not in ("accept", "reject"):
            raise ValueError("A decision must be accept or reject.")
        if row["decision"] == "accept" and not nonempty(row.get("edited_body")):
            raise ValueError("An acceptance needs the complete edited copy.")
        if type(row.get("context_complete")) is not bool:
            raise ValueError(
                "Record for each reviewed draft whether the vault supplied the needed context."
            )
        reviewed[identity] = row
    return receipt["reviewer_role"], reviewed


def score(args):
    cohort, run = completed_run(args)
    role, reviews = load_review(args.review, run) if args.review else (None, {})
    ids = {row["reader_id"] for row in run["rows"]}
    audit = load_audit(args.audit, run, ids) if args.audit else None
    results = []
    offline = accepted_light = changed = words = context_hits = 0
    for case, row in zip(cohort["cases"], run["rows"]):
        ready = complete(row)
        offline += ready
        reviewed = reviews.get(row["reader_id"])
        if reviewed and reviewed["decision"] == "accept" and not ready:
            raise ValueError("A failed request cannot count as an accepted draft.")
        measurement = None
        if reviewed:
            context_hits += reviewed["context_complete"]
            if reviewed["decision"] == "accept":
                measurement = comparison(
                    row["body"], email_body(reviewed["edited_body"])
                )
                edit_rate = measurement["rate"]
                changed += measurement["distance"]
                words += measurement["draft_words"]
                accepted_light += (
                    edit_rate is not None and edit_rate < LIGHT_EDIT_THRESHOLD
                )
        results.append(
            {
                "id": case["id"],
                "reader_id": row["reader_id"],
                "kind": case["kind"],
                "stage": row["stage"],
                "issue": row.get("issue"),
                "ready_offline": ready,
                "seconds": row.get("seconds"),
                "editorial": reviewed["decision"] if reviewed else None,
                "edit": measurement,
                "reference_distance": comparison(
                    row["body"], email_body(case["reference"])
                )
                if ready
                else None,
            }
        )
    count = len(results)
    rated = len(reviews)
    offline_rate = fraction(offline, count)
    coverage = fraction(rated, count)
    acceptance = fraction(accepted_light, count)
    edit_size = fraction(changed, words)
    context_rate = fraction(context_hits, rated)
    factual = audit_summary(audit, count)
    targets = {
        "offline_completion": metric_target(offline_rate, 1),
        "light_edit_acceptance": metric_target(acceptance, 0.8)
        if rated == count
        else "unmeasured",
        "edit_size": metric_target(edit_size, LIGHT_EDIT_THRESHOLD, strict=True)
        if rated == count
        else "unmeasured",
        "context_hit_rate": metric_target(context_rate, 0.9)
        if rated == count
        else "unmeasured",
        "factual_audit": factual["status"],
    }
    status = (
        "fail"
        if "fail" in targets.values()
        else "pass"
        if all(status == "pass" for status in targets.values())
        else "unmeasured"
    )
    kinds = sorted({row["kind"] for row in results})
    customer = cohort["origin"] == "customer" and role == "customer"
    report = {
        "run_id": run["run_id"],
        "cohort_sha256": run["cohort_sha256"],
        "runtime_sha256": run["runtime_sha256"],
        "model_digests": run["model_digests"],
        "config_sha256": run["config_sha256"],
        "origin": cohort["origin"],
        "scope": run.get("scope", "source_snapshot"),
        "reviewer_role": role,
        "kinds": kinds,
        "unmeasured_kinds": sorted(set(OUTPUTS) - set(kinds)),
        "offline_completion": offline_rate,
        "review_coverage": coverage,
        "light_edit_acceptance": acceptance,
        "edit_size": edit_size,
        "context_hit_rate": context_rate,
        "factual_audit": factual,
        "targets": targets,
        "cohort_gate": status,
        "customer_gate": status if customer else "unmeasured",
        "all_output_customer_gate": status
        if customer and set(kinds) == set(OUTPUTS)
        else "unmeasured",
        "cases": results,
    }
    write_json(args.out, report)
    print(
        json.dumps(
            {
                "cohort_gate": status,
                "customer_gate": report["customer_gate"],
                "all_output_customer_gate": report["all_output_customer_gate"],
                "kinds": kinds,
            },
            indent=2,
        )
    )
    gate = (
        report["all_output_customer_gate"]
        if args.require_all_outputs
        else report["cohort_gate"]
    )
    return int(gate != "pass")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    capturer = commands.add_parser(
        "capture",
        help="Save approved workspace jobs and their original evidence locally.",
    )
    capturer.add_argument(
        "--workspace",
        type=Path,
        required=True,
        help="Mounted workspace directory that contains desk.sqlite3 and vault.",
    )
    capturer.set_defaults(callback=capture)
    generator = commands.add_parser(
        "generate", help="Run the app on a frozen local source snapshot."
    )
    generator.add_argument(
        "--scratch",
        type=Path,
        required=True,
        help="Private local directory for temporary workspaces.",
    )
    generator.add_argument(
        "--config", type=Path, help="Optional copy of the release harness settings."
    )
    generator.add_argument("--writer", default="auto", choices=("auto", "recorded"))
    reviewer = commands.add_parser(
        "packet", help="Create a shuffled review packet without reference drafts."
    )
    reviewer.add_argument("--seed", type=int, default=42)
    evaluator = commands.add_parser(
        "score",
        help="Measure the full cohort using private reviewer and audit receipts.",
    )
    evaluator.add_argument("--review", type=Path)
    evaluator.add_argument("--audit", type=Path)
    evaluator.add_argument(
        "--require-all-outputs",
        action="store_true",
        help="Require an audited customer cohort covering every output kind for a successful exit.",
    )
    for command, callback in (
        (generator, generate),
        (reviewer, packet),
        (evaluator, score),
    ):
        command.add_argument("cohort", type=Path)
        command.add_argument("--run", type=Path, required=True)
        command.set_defaults(callback=callback)
        if command is not generator:
            command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        return args.callback(args)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Golden evaluation stopped. {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
