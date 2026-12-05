"""Evidence-linked ideas and deliberate concept selection."""

import json
import re
from itertools import combinations
from uuid import uuid4

import journal
from judgments import evidence_from, supported_forms
from vault import digest, now
from workflow_evidence import snapshot

SOURCES = set(journal.SOURCES) | {"Shared journal"}
ROLES = {
    "observation": "Observation",
    "constraint": "Constraint",
    "related": "Related work",
}
CONCEPT = {
    "title": "Concept name",
    "approach": "Proposed approach",
    "benefit": "Intended benefit",
    "constraints": "Constraints to test",
    "questions": "Open questions",
}
COMMON = frozenset(
    (
        "the",
        "with",
        "when",
        "what",
        "that",
        "which",
        "there",
        "this",
        "from",
        "their",
        "using",
        "have",
        "about",
        "will",
        "could",
        "into",
        "they",
        "then",
    )
)


def _text(value, label, limit, required=False):
    if (
        not isinstance(value, str)
        or len(value) > limit
        or required
        and not value.strip()
    ):
        raise ValueError(f"Enter {label.lower()} with at most {limit:,} characters.")
    return value.strip()


def _terms(text):
    return set(re.findall(r"[^\W_]{4,}", text.casefold())) - COMMON


def _source(note, topic):
    if note["source"] == "Shared journal":
        note = {**note, "last_synced": note["observed"]}
    item = snapshot(note)
    lines = [line.strip() for line in item["body"].splitlines() if line.strip()]
    terms = _terms(topic)
    if note["source"] == "Google Calendar":
        lines = [
            line for line in lines if line.startswith(("Starts:", "Ends:", "Status:"))
        ]
    ranked = sorted(lines, key=lambda line: -len(_terms(line) & terms))
    excerpt = ranked[0][:700] if ranked and item["content_available"] else ""
    return {**item, "captured": now(), "excerpt": excerpt}


def available(item, notes):
    current = notes.get(item["id"])
    if current is None:
        return "unavailable"
    same = digest(current["body"]) == item["digest"]
    if item["source"] == "Shared journal" and (
        not same or current["title"] != item["title"]
    ):
        return "unavailable"
    return "cached" if same else "updated"


def save(fields, previous, notes):
    if not isinstance(fields, dict):
        raise TypeError("Enter a topic and choose its source records.")
    title = _text(fields.get("title"), "Topic name", 160, True)
    problem = _text(fields.get("problem", ""), "Problem or question", 2200)
    note = _text(fields.get("notes", ""), "Your observations", 4000)
    selected = fields.get("evidence", [])
    if not isinstance(selected, list) or len(selected) > 10:
        raise ValueError("Choose up to ten idea sources.")
    old = {row["id"]: row for row in (previous or {}).get("evidence", [])}
    evidence = {}
    for row in selected:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise TypeError("Choose a source for this idea.")
        identity = row["id"]
        role = row.get("role")
        if role not in ROLES:
            raise ValueError("Choose a relationship for each source.")
        captured = old.get(identity)
        if not captured:
            source = notes.get(identity)
            if source is None or source["source"] not in SOURCES:
                raise ValueError("This idea source is unavailable.")
            captured = _source(source, title + " " + problem)
        evidence[identity] = {
            **captured,
            "role": role,
            "confirmed": row.get("confirmed") is True,
            "connection": _text(
                row.get("connection", ""), "Your source connection note", 800
            ),
        }
    return {
        "title": title,
        "problem": problem,
        "notes": note,
        "evidence": list(evidence.values()),
        "links": [
            row
            for row in (previous or {}).get("links", [])
            if all(key in evidence for key in (row["left"], row["right"]))
        ],
        "concepts": (previous or {}).get("concepts", []),
        "chosen": (previous or {}).get("chosen"),
        "review": None,
    }


def source_view(item, notes):
    live = available(item, notes)
    if live == "unavailable":
        return {
            **{
                key: item[key]
                for key in (
                    "id",
                    "source",
                    "role",
                    "confirmed",
                    "captured",
                    "connection",
                )
            },
            "availability": live,
        }
    return {**item, "availability": live}


def candidate_links(entry, notes):
    material = [
        row
        for row in entry["evidence"]
        if row["excerpt"] and available(row, notes) != "unavailable"
    ]
    accepted = {(link["left"], link["right"]): link for link in entry["links"]}
    links = []
    for first, second in combinations(sorted(material, key=lambda item: item["id"]), 2):
        left, right = first["id"], second["id"]
        shared = _terms(first["title"] + " " + first["excerpt"]) & _terms(
            second["title"] + " " + second["excerpt"]
        )
        prior = accepted.get((left, right))
        if len(shared) >= 2 or prior:
            links.append(
                {
                    "left": left,
                    "right": right,
                    "terms": sorted(shared)[:6],
                    "confirmed": bool(prior),
                    "connection": prior["connection"] if prior else "",
                }
            )
    return links[:25]


def confirm_link(entry, fields):
    if not isinstance(fields, dict):
        raise TypeError("Choose the two records to associate.")
    pair = [fields.get(key) for key in ("left", "right")]
    choices = {row["id"] for row in entry["evidence"]}
    if (
        any(not isinstance(key, str) or key not in choices for key in pair)
        or pair[0] == pair[1]
    ):
        raise ValueError("Choose two different selected records.")
    left, right = sorted(pair)
    current = [
        row for row in entry["links"] if (left, right) != (row["left"], row["right"])
    ]
    if fields.get("confirmed") is True:
        current.append(
            {
                "left": left,
                "right": right,
                "connection": _text(
                    fields.get("connection", ""), "A connection description", 800, True
                ),
            }
        )
    return {**entry, "links": current, "review": None}


def _confirmed(entry, notes):
    return [
        row
        for row in entry["evidence"]
        if row["confirmed"]
        and row["excerpt"]
        and available(row, notes) != "unavailable"
    ]


def _options(entry):
    technical = re.search(
        r"\b(?:setup|install|onboarding|developer|preflight)\b",
        entry["title"] + " " + entry["problem"],
        re.IGNORECASE,
    )
    if technical:
        return [
            (
                "Clearer setup checklist",
                "Put the repeated setup steps and checks into one updated checklist.",
                "Reduce ambiguity about what a new environment requires.",
                "Which steps are repeatable across the supported environments?",
            ),
            (
                "Local preflight checker",
                "Build a local read-only check for documented prerequisites and report missing items.",
                "Catch missing prerequisites before setup starts.",
                "Which developer environments and dependency versions should the checker support?",
            ),
            (
                "Reusable setup package",
                "Package the common setup steps as a reusable installation entry point.",
                "Reduce how often someone must repeat the same setup sequence.",
                "Which settings or credentials require a manual step?",
            ),
        ]
    return [
        (
            "Clearer checklist",
            "Turn the recurring work into a short checklist with a verified sequence.",
            "Make the next attempt easier to repeat.",
            "Which steps are shared across the cases in these records?",
        ),
        (
            "Early validation",
            "Add a check for known prerequisites before the work begins.",
            "Surface missing inputs earlier.",
            "What inputs can be checked using reliable local information?",
        ),
        (
            "Reusable template",
            "Gather the recurring inputs, steps, and outputs into a reusable template.",
            "Reduce repeated work when the same situation returns.",
            "Which variations need to remain editable?",
        ),
    ]


def proposals(entry, notes):
    sources = _confirmed(entry, notes)
    constraints = [row["excerpt"] for row in sources if row["role"] == "constraint"]
    return [
        {
            "title": title,
            "approach": approach,
            "benefit": benefit,
            "constraints": "\n".join(constraints)[:1700]
            or "Confirm the practical constraints before implementation.",
            "questions": question,
            "motivation": [row["id"] for row in sources],
            "origin": "rule-based proposal",
        }
        for title, approach, benefit, question in _options(entry)
    ]


def model_request(entry, notes, model):
    sources = _confirmed(entry, notes)
    source_ids = [row["id"] for row in sources]
    motivation = {
        "type": "array",
        "items": {"type": "string"},
        "maxItems": min(len(source_ids), 4),
    }
    if source_ids:
        motivation["items"]["enum"] = source_ids
        motivation["minItems"] = 1
    fields = {key: {"type": "string"} for key in CONCEPT} | {"motivation": motivation}
    schema = {
        "type": "object",
        "required": ["concepts"],
        "additionalProperties": False,
        "properties": {
            "concepts": {
                "type": "array",
                "minItems": 2,
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": fields,
                    "required": list(fields),
                    "additionalProperties": False,
                },
            }
        },
    }
    return {
        "model": model,
        "stream": False,
        "think": False,
        "format": schema,
        "system": 'Suggest two or three alternative concepts. Each item must have "title", "approach", '
        '"benefit", "constraints", "questions", and "motivation" containing a list of exact '
        'source IDs from the input when present. Return {"concepts":[...]}. Keep each written field to one short sentence. '
        "Label unknowns as questions and keep all approaches hypothetical.",
        "prompt": json.dumps(
            {
                "topic": entry["title"],
                "problem": entry["problem"],
                "author_observations": entry["notes"],
                "confirmed_sources": [
                    {
                        "id": row["id"],
                        "title": row["title"],
                        "role": row["role"],
                        "quote": row["excerpt"],
                    }
                    for row in sources
                ],
            },
            ensure_ascii=False,
        ),
        "options": {"temperature": 0.4, "num_predict": 620},
    }


def _concept(fields, allowed):
    result = {
        key: _text(
            fields.get(key, ""),
            label,
            180 if key == "title" else 1800,
            key in {"title", "approach"},
        )
        for key, label in CONCEPT.items()
    }
    ids = fields.get("motivation", [])
    if (
        not isinstance(ids, list)
        or len(ids) > 10
        or any(not isinstance(key, str) or key not in allowed for key in ids)
    ):
        raise ValueError(
            "Choose motivating observations from confirmed, readable idea sources."
        )
    return {**result, "motivation": list(dict.fromkeys(ids))}


def model_proposals(output, entry, notes):
    allowed = {row["id"] for row in _confirmed(entry, notes)}
    try:
        decoded = json.loads(output)
        if not isinstance(decoded, dict) or not isinstance(
            decoded.get("concepts"), list
        ):
            return []
        result = []
        for candidate in decoded["concepts"][:3]:
            if not isinstance(candidate, dict):
                continue
            try:
                concept = _concept(candidate, allowed)
            except ValueError:
                continue
            result.append(
                {
                    **concept,
                    "origin": "local model proposal",
                    "model_scope": sorted(allowed),
                }
            )
        return result
    except ValueError:
        return []


def add_proposals(entry, rows):
    room = 15 - len(entry["concepts"])
    if room <= 0:
        raise ValueError("This idea already has 15 alternative concepts.")
    evidence = {row["id"]: row for row in entry["evidence"]}
    concepts = []
    for row in rows[:room]:
        basis = [evidence[key] for key in row["motivation"]]
        inspected = [evidence[key] for key in row.get("model_scope", row["motivation"])]
        concepts.append(
            {
                **row,
                "id": uuid4().hex,
                "saved": now(),
                "edited": False,
                "basis": basis,
                "inspected": inspected,
            }
        )
    return {**entry, "concepts": [*entry["concepts"], *concepts], "review": None}


def save_concept(entry, fields, notes):
    if not isinstance(fields, dict):
        raise TypeError("Enter the concept fields.")
    identity = fields.get("concept")
    old = next((row for row in entry["concepts"] if row["id"] == identity), None)
    if identity and old is None:
        raise ValueError("Choose a saved concept.")
    allowed = {row["id"] for row in _confirmed(entry, notes)} | set(
        (old or {}).get("motivation", [])
    )
    new = _concept(fields, allowed)
    if old:
        changed = any(old[key] != value for key, value in new.items())
        by_id = {row["id"]: row for row in [*entry["evidence"], *old["basis"]]}
        updated = {
            **old,
            **new,
            "edited": old["edited"] or changed,
            "saved": now() if changed else old["saved"],
            "basis": [by_id[key] for key in new["motivation"]],
        }
        return {
            **entry,
            "concepts": [
                updated if row["id"] == identity else row for row in entry["concepts"]
            ],
            "review": None,
        }
    return add_proposals(entry, [{**new, "origin": "author concept"}])


def choose(entry, identity):
    if not any(row["id"] == identity for row in entry["concepts"]):
        raise ValueError("Choose a saved concept before review.")
    return {**entry, "chosen": identity, "review": None}


def review(entry):
    if not entry["chosen"]:
        raise ValueError("Choose a concept before reviewing its export.")
    return {**entry, "review": {"concept": entry["chosen"], "checked": now()}}


def recapture(entry, notes):
    material = [
        {**row, **_source(notes[row["id"]], entry["title"] + " " + entry["problem"])}
        if row["id"] in notes
        else row
        for row in entry["evidence"]
    ]
    return {**entry, "evidence": material, "review": None}


def concept_view(concept, notes):
    inspected = [*concept["inspected"], *concept["basis"]]
    shared = [row for row in inspected if row["source"] == "Shared journal"]
    masked = concept["origin"] != "author concept" and any(
        available(row, notes) == "unavailable" for row in shared
    )
    visible = {
        key: value
        for key, value in concept.items()
        if key not in {"inspected", "model_scope"}
    }
    visible["basis"] = [source_view(row, notes) for row in concept["basis"]]
    visible["shared_sources"] = sorted({row["id"] for row in shared})
    if masked:
        visible.update(
            {key: "" for key in CONCEPT}
            | {"title": "Proposal unavailable", "masked": True}
        )
    return visible


def shared_brief(entry, notes, size):
    concept = next(
        (row for row in entry["concepts"] if row["id"] == entry["chosen"]), None
    )
    if not concept or not concept["basis"]:
        raise ValueError(
            "Choose an evidence-backed concept for the shared review queue."
        )
    if any(
        row["source"] == "Shared journal"
        for row in [*concept["basis"], *concept["inspected"]]
    ):
        raise ValueError(
            "Concepts based on shared journal text can be reviewed with the local export."
        )
    pack = []
    context = []
    for source in concept["basis"]:
        row = notes.get(source["id"])
        if row is None or available(source, notes) != "cached":
            raise ValueError(
                "Review source changes before adding the concept brief to the queue."
            )
        quote = source["excerpt"].strip()
        if quote:
            record = {**row, "body": quote, "source_digest": digest(row["body"])}
            fact = next(iter(evidence_from([record], brief=True)), None)
            if fact:
                phrasing = supported_forms(fact, "brief", None)[0]
                context.append(f"{phrasing} [[{row['id']}]]")
                pack.append(record)
    if not pack:
        raise ValueError("Include current readable evidence for the concept brief.")
    proposed = "Proposed approach. " + " ".join(concept["approach"].split())
    next_step = (
        "Open question. " + " ".join(concept["questions"].split())
        if concept["questions"]
        else "Review the proposed approach with the team."
    )
    body = "\n\n".join(
        [
            "# Internal brief",
            "## Context",
            *context,
            "## Discussion",
            proposed,
            "## Next step",
            next_step,
        ]
    )
    if len(body.encode()) > size:
        raise ValueError(
            "The concept brief exceeds the configured draft length. Shorten the concept or export it locally."
        )
    return concept["title"], body, pack, [proposed, next_step]


def export(entry, notes):
    if not entry["review"]:
        raise ValueError("Review the selected concept before exporting it.")
    concept = concept_view(
        next(
            row for row in entry["concepts"] if row["id"] == entry["review"]["concept"]
        ),
        notes,
    )
    lines = [
        "# " + concept["title"],
        f"Topic · {entry['title']}",
        "## Problem",
        entry["problem"] or "Unresolved",
        "## Author observations",
        entry["notes"] or "None recorded",
    ]
    for key in list(CONCEPT)[1:]:
        lines.extend(["## " + CONCEPT[key], concept[key] or "Unresolved"])
    lines.append("## Selected evidence and related work")
    for row in concept["basis"]:
        lines.extend(
            [
                f"### {row.get('title', row['source'])}",
                f"{ROLES[row['role']]} · {row['source']} · captured {row['captured']} · {row['availability']}",
            ]
        )
        if row.get("excerpt"):
            lines.append("> " + row["excerpt"])
    return "\n\n".join(lines) + "\n"
