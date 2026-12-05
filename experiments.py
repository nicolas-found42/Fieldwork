"""Versioned local experiment plans and deterministic outcome assessments."""

import re
from datetime import date
from decimal import Decimal, localcontext
from fractions import Fraction
from uuid import uuid4

from data_lab import DECIMAL
from vault import digest, now
from workflow_evidence import snapshot

GROUPS = ("baseline", "intervention")
PLAN_TEXTS = {
    "hypothesis": 2000,
    "method": 2000,
    "baseline_strategy": 1600,
    "measure": 160,
    "units": 40,
    "planned_observations": 1600,
}
REQUIRED_PLAN = {
    "hypothesis": "hypothesis",
    "method": "method",
    "baseline_strategy": "baseline strategy",
    "measure": "measure",
    "units": "units",
    "direction": "direction of improvement",
    "minimum_change": "minimum change",
    "baseline_count": "baseline sample size",
    "intervention_count": "intervention sample size",
}


def text(data, key, limit):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise ValueError(
            f"{key.replace('_', ' ').capitalize()} must be at most {limit:,} characters."
        )
    return value.strip()


def _date(data, key):
    value = text(data, key, 10)
    if value:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError:
            raise ValueError(f"Choose a valid {key.replace('_', ' ')}.") from None
    return value


def _source(identity, earlier, records, refresh):
    if not isinstance(identity, str):
        raise TypeError("Select a source from the vault.")
    if not identity:
        return None
    if earlier and earlier["id"] == identity and not refresh:
        return earlier
    if identity not in records:
        raise ValueError("A selected source is unavailable. Inspect the current vault.")
    source = records[identity]
    saved = snapshot(source)
    if source["source"] == "Taming the Dragon":
        saved["coverage"] = (
            "Selected local Dragon export."
            if source.get("historical_snapshot")
            else "Selected record from a bounded Dragon scan."
        )
    return saved


def _plan(fields, prior, records):
    if not isinstance(fields, dict):
        raise TypeError("Enter the experiment plan fields.")
    plan = {key: text(fields, key, limit) for key, limit in PLAN_TEXTS.items()}
    for key in ("planned_start", "planned_end"):
        plan[key] = _date(fields, key)
    if (
        plan["planned_start"]
        and plan["planned_end"]
        and plan["planned_end"] < plan["planned_start"]
    ):
        raise ValueError("The planned end must follow the planned start.")
    direction = text(fields, "direction", 10)
    if direction not in {"", "decrease", "increase"}:
        raise ValueError("Choose whether the measure should decrease or increase.")
    minimum = text(fields, "minimum_change", 32)
    if minimum and (not DECIMAL.fullmatch(minimum) or Decimal(minimum) < 0):
        raise ValueError("Enter a nonnegative decimal for the minimum change.")
    plan.update(direction=direction, minimum_change=minimum)
    for group in GROUPS:
        key = group + "_count"
        count = text(fields, key, 3)
        if count and (
            not re.fullmatch(r"[0-9]{1,3}", count) or not 1 <= int(count) <= 200
        ):
            raise ValueError(f"Choose between 1 and 200 planned {group} observations.")
        plan[key] = str(int(count)) if count else ""
    plan["source"] = _source(
        fields.get("source", ""),
        (prior or {}).get("source"),
        records,
        fields.get("refresh") is True,
    )
    return plan


def _observations(rows, previous, records):
    if (
        not isinstance(rows, list)
        or len(rows) > 400
        or any(not isinstance(row, dict) for row in rows)
    ):
        raise ValueError("Enter up to 400 baseline and intervention observations.")
    saved = {row["id"]: row for row in previous}
    seen, output = set(), []
    for row in rows:
        identity = row.get("id", "") or uuid4().hex
        if (
            not isinstance(identity, str)
            or not re.fullmatch(r"[a-f0-9]{32}", identity)
            or identity in seen
        ):
            raise ValueError("Each observation must have a unique identifier.")
        seen.add(identity)
        group = row.get("group")
        if group not in GROUPS:
            raise ValueError("Choose a baseline or intervention observation.")
        prior = saved.get(identity, {})
        output.append(
            {
                "id": identity,
                "group": group,
                "value": text(row, "value", 100),
                "units": text(row, "units", 40),
                "date": _date(row, "date"),
                "notes": text(row, "notes", 1000),
                "confirmed": row.get("confirmed") is True,
                "source": _source(
                    row.get("source", ""),
                    prior.get("source"),
                    records,
                    row.get("refresh") is True,
                ),
            }
        )
    return output


def normalize(data, records, previous=None):
    if not isinstance(data, dict):
        raise TypeError("Enter experiment fields before saving.")
    title = text(data, "title", 160)
    if not title:
        raise ValueError("Name the experiment before saving.")
    history = list((previous or {}).get("plans", ()))
    old_rows = (previous or {}).get("observations", [])
    rows = _observations(data.get("observations", []), old_rows, records)
    observations_started = bool(
        rows or old_rows or (previous or {}).get("observations_started")
    )
    current = _plan(data.get("plan"), history[-1]["plan"] if history else None, records)
    if not history or history[-1]["plan"] != current:
        history.append(
            {
                "version": len(history) + 1,
                "saved": now(),
                "observations_on_file": observations_started,
                "plan": current,
            }
        )
    applicable = data.get("assessment_plan")
    if applicable in (None, ""):
        applicable = history[-1]["version"]
    if type(applicable) is not int or not 1 <= applicable <= len(history):
        raise ValueError("Select a saved plan version for the assessment.")
    return {
        "title": title,
        "plans": history,
        "observations": rows,
        "observations_started": observations_started,
        "activity_confirmed": data.get("activity_confirmed") is True,
        "assessment_plan": applicable,
        "conclusion": text(data, "conclusion", 2200),
    }


def editable(entry):
    if not entry:
        return {"title": "", "plan": {}, "observations": []}
    plan = entry["plans"][-1]["plan"]
    return {
        "title": entry["title"],
        "plan": {**plan, "source": (plan["source"] or {}).get("id", "")},
        "observations": [
            {**row, "source": (row["source"] or {}).get("id", "")}
            for row in entry["observations"]
        ],
        "activity_confirmed": entry["activity_confirmed"],
        "assessment_plan": entry["assessment_plan"],
        "conclusion": entry["conclusion"],
    }


def apply(action, fields, previous, records):
    data = editable(previous)
    allowed = (
        "save_experiment_plan",
        "save_experiment_observation",
        "remove_experiment_observation",
        "save_experiment_assessment",
        "review_experiment",
    )
    if action not in allowed:
        raise ValueError("Choose an experiment action.")
    if action != "save_experiment_plan" and not previous:
        raise ValueError("Save the experiment plan before adding observations.")
    if not isinstance(fields, dict):
        raise TypeError("Enter the experiment fields before saving.")
    if action == "save_experiment_plan":
        data.update(
            title=fields.get("title", ""), plan=fields.get("plan"), assessment_plan=None
        )
    elif action in {"save_experiment_observation", "remove_experiment_observation"}:
        identity = fields.get("id", "")
        rows = data["observations"]
        index = next((i for i, row in enumerate(rows) if row["id"] == identity), None)
        if identity and index is None:
            raise ValueError("This observation is no longer available.")
        if action == "remove_experiment_observation":
            if index is None:
                raise ValueError("Choose a saved observation.")
            rows.pop(index)
        elif index is None:
            rows.append(fields)
        else:
            rows[index] = fields
    elif action == "save_experiment_assessment":
        data.update(
            {
                key: fields[key]
                for key in ("activity_confirmed", "assessment_plan", "conclusion")
            }
        )
    entry = normalize(data, records, previous)
    if action == "review_experiment":
        entry["reviewed"] = {"at": now(), **display(entry, records)["assessment"]}
    elif (
        previous
        and previous.get("reviewed")
        and entry
        == {
            key: value
            for key, value in previous.items()
            if key not in {"revision", "saved", "reviewed"}
        }
    ):
        entry["reviewed"] = previous["reviewed"]
    return entry


def _visible(source, records):
    if not source:
        return None
    current = records.get(source["id"])
    if current is None:
        return {
            "id": source["id"],
            "source": source["source"],
            "observed": source["observed"],
            "availability": "unavailable",
        }
    return {
        **source,
        "availability": "cached"
        if digest(current["body"]) == source["digest"]
        else "updated",
    }


def _comparison_value(value):
    if value is None:
        return None
    with localcontext() as context:
        context.prec = 12
        formatted = format(Decimal(value.numerator) / Decimal(value.denominator), "f")
    return {"display": formatted, "exact": str(value)}


def assess(entry):
    version = entry["plans"][entry["assessment_plan"] - 1]
    plan = version["plan"]
    missing = [label for key, label in REQUIRED_PLAN.items() if not plan[key]]
    reasons = ["Missing plan fields: " + ", ".join(missing) + "."] if missing else []
    if not entry["activity_confirmed"]:
        reasons.append("The intervention is still marked as planned.")
    samples = {group: [] for group in GROUPS}
    excluded = []
    for row in entry["observations"]:
        group = row["group"]
        if not row["confirmed"]:
            reason = "Observation unconfirmed."
        elif not DECIMAL.fullmatch(row["value"]):
            reason = "Missing or invalid decimal measurement."
        elif not plan["units"] or row["units"].casefold() != plan["units"].casefold():
            reason = "Observation units differ from the plan."
        elif row["source"] and row["source"]["availability"] != "cached":
            reason = "Selected evidence is unavailable or has changed."
        elif row["source"] and not row["source"]["content_available"]:
            reason = "Selected source contents are unavailable."
        else:
            samples[group].append((row["id"], Fraction(Decimal(row["value"]))))
            continue
        excluded.append({"id": row["id"], "group": group, "reason": reason})
        if row["confirmed"]:
            reasons.append(reason)
    for group in GROUPS:
        expected = plan[group + "_count"]
        if expected and len(samples[group]) < int(expected):
            reasons.append(
                f"The {group} has {len(samples[group])} of {expected} required observations."
            )
    means = {
        group: sum((value for _, value in values), Fraction(0)) / len(values)
        if values
        else None
        for group, values in samples.items()
    }
    delta = None
    if all(value is not None for value in means.values()):
        delta = means["intervention"] - means["baseline"]
    outcome = "inconclusive"
    if not reasons and delta is not None:
        target = Fraction(Decimal(plan["minimum_change"]))
        comparison = (
            delta <= -target if plan["direction"] == "decrease" else delta >= target
        )
        outcome = "met" if comparison else "not met"
    return {
        "plan_version": version["version"],
        "observations_on_file": version["observations_on_file"],
        "outcome": outcome,
        "formula": "Intervention mean minus baseline mean. Each mean equals the sum of included values divided by their count.",
        "units": plan["units"],
        "used": {
            group: [identity for identity, _ in rows] for group, rows in samples.items()
        },
        "excluded": excluded,
        "means": {group: _comparison_value(value) for group, value in means.items()},
        "change": _comparison_value(delta),
        "limits": list(dict.fromkeys(reasons)),
    }


def display(entry, records):
    visible = {
        **entry,
        "plans": [
            {
                **version,
                "plan": {
                    **version["plan"],
                    "source": _visible(version["plan"]["source"], records),
                },
            }
            for version in entry["plans"]
        ],
        "observations": [
            {**row, "source": _visible(row["source"], records)}
            for row in entry["observations"]
        ],
    }
    return {**visible, "assessment": assess(visible)}
