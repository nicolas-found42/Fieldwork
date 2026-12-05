"""Author-controlled story facts, branch history, and continuity review."""

import json
import re
from uuid import uuid4

from vault import digest, now

FORMATS = {"fiction": "Fiction", "script": "Script", "game": "Game narrative"}
KINDS = {"character": "Character", "location": "Location", "timeline": "Timeline"}
ISLAND = re.compile(
    r"\b(?:never (?:left|leaves|been off|travel(?:ed|led) away from)|"
    r"(?:has|had|have) not (?:left|been off))\b.{0,24}\bisland\b",
    re.IGNORECASE,
)
MAINLAND = re.compile(
    r"\b(?:visited|travel(?:ed|led) to|went to|been to|was on|were on|lived on|"
    r"grew up on|remember .{1,60} from)\b.{0,32}\bmainland\b",
    re.IGNORECASE,
)
UNCERTAIN = re.compile(
    r"\b(?:maybe|might|rumor|could have|dreamed|imagined|if)\b", re.IGNORECASE
)
NEGATED = re.compile(
    r"\b(?:never|not|didn['’]t|haven['’]t|hadn['’]t|hasn['’]t)\b", re.IGNORECASE
)


def text(value, label, limit, required=False):
    if (
        not isinstance(value, str)
        or len(value) > limit
        or (required and not value.strip())
    ):
        raise ValueError(f"Enter {label} with at most {limit:,} characters.")
    return value.strip()


def scene_text(value):
    if not isinstance(value, str) or len(value) > 12000:
        raise ValueError("Enter scene text of at most 12,000 characters.")
    return value


def _find(items, identity, label):
    for item in items:
        if item["id"] == identity:
            return item
    raise ValueError(f"Choose a saved {label}.")


def scene_and_branch(story, scene, branch):
    row = _find(story["scenes"], scene, "scene")
    return row, _find(row["branches"], branch, "scene branch")


def _refs(story, identities):
    if (
        not isinstance(identities, list)
        or len(identities) > 16
        or any(not isinstance(key, str) for key in identities)
    ):
        raise ValueError("Choose up to 16 story references.")
    return [
        _find(story["facts"], key, "story reference")
        for key in dict.fromkeys(identities)
    ]


def _branch(title, body="", references=(), *, parent="", origin="author"):
    return {
        "id": uuid4().hex,
        "title": title,
        "body": body,
        "parent": parent,
        "origin": origin,
        "references": [row["id"] for row in references],
        "saved": now(),
        "review": None,
        "dismissed": [],
    }


def _scene(story, fields):
    if len(story["scenes"]) >= 60:
        raise ValueError("This story already has 60 scenes.")
    title = text(fields.get("title"), "a scene name", 160, True)
    body = scene_text(fields.get("body", ""))
    branch = _branch("Original", body)
    story["scenes"].append(
        {
            "id": uuid4().hex,
            "title": title,
            "chosen": branch["id"],
            "branches": [branch],
        }
    )


def _fact(story, fields):
    kind = fields.get("kind")
    if kind not in KINDS or (not fields.get("fact") and len(story["facts"]) >= 120):
        raise ValueError(
            "Choose a reference type for a story with space for another reference."
        )
    name = text(fields.get("name"), "a reference name", 120, True)
    claim = text(fields.get("claim"), "a story fact", 600, True)
    counterexample = text(fields.get("counterexample", ""), "a conflicting phrase", 240)
    origin = {"kind": "author"}
    if fields.get("branch"):
        scene, branch = scene_and_branch(story, fields.get("scene"), fields["branch"])
        quote = text(fields.get("quote"), "the exact scene passage", 600, True)
        if quote not in branch["body"]:
            raise ValueError("Use a verbatim passage from the identified scene branch.")
        origin = {
            "kind": "scene",
            "scene": scene["id"],
            "scene_title": scene["title"],
            "branch": branch["id"],
            "branch_title": branch["title"],
            "quote": quote,
        }
    identity = fields.get("fact")
    if identity:
        existing = _find(story["facts"], identity, "story reference")
        if existing["origin"]["kind"] == "scene" and origin["kind"] == "author":
            origin = existing["origin"]
    fact = {
        "id": identity or uuid4().hex,
        "kind": kind,
        "name": name,
        "claim": claim,
        "counterexample": counterexample,
        "origin": origin,
        "approved": "",
    }
    if identity:
        story["facts"][story["facts"].index(existing)] = fact
    else:
        story["facts"].append(fact)


def _review_key(story, branch):
    facts = _refs(story, branch["references"])
    return digest(json.dumps([branch["body"], facts], sort_keys=True))


def _finding(branch, fact, fragment, description, uncertain):
    return {
        "id": digest("\0".join((branch["id"], fact["id"], fact["claim"], fragment)))[
            :24
        ],
        "fact": fact["id"],
        "reference": fact["claim"],
        "subject": fact["name"],
        "passage": fragment,
        "description": description,
        "certainty": "uncertain" if uncertain else "potential contradiction",
    }


def _deterministic(story, branch):
    findings = []
    approved = [fact for fact in _refs(story, branch["references"]) if fact["approved"]]
    for fact in approved:
        command = fact["counterexample"].casefold()
        name = re.compile(
            r"(?<!\w)" + re.escape(fact["name"]) + r"(?!\w)", re.IGNORECASE
        )
        stays_on_island = ISLAND.search(fact["claim"])
        for fragment in re.split(r"(?<=[.!?])\s+|\n+", branch["body"]):
            if not fragment or len(fragment) > 1000:
                continue
            if command and command in fragment.casefold():
                findings.append(
                    _finding(
                        branch,
                        fact,
                        fragment,
                        "The scene includes the phrase marked as conflicting with this approved fact.",
                        bool(UNCERTAIN.search(fragment)),
                    )
                )
            elif stays_on_island and (travel := MAINLAND.search(fragment)):
                prefix = fragment[: travel.start()]
                if NEGATED.search(prefix):
                    continue
                named_subject = any(
                    re.fullmatch(
                        r"\s+(?:(?:has|had|once|previously|already)\s+)*",
                        prefix[actor.end() :],
                        re.IGNORECASE,
                    )
                    for actor in name.finditer(prefix)
                )
                named_dialogue = bool(
                    re.match(
                        re.escape(fact["name"]) + r"\s*:\s*.*\bI\b",
                        prefix,
                        re.IGNORECASE,
                    )
                )
                has_actor = named_subject or named_dialogue
                uncertain = not has_actor or bool(UNCERTAIN.search(fragment))
                findings.append(
                    _finding(
                        branch,
                        fact,
                        fragment,
                        "The passage may imply a previous mainland visit. Check who is speaking or acting."
                        if uncertain
                        else "The passage implies a previous mainland visit for this character.",
                        uncertain,
                    )
                )
    unique = {row["id"]: row for row in findings}
    return list(unique.values())[:30]


def apply(story, action, fields):
    if not isinstance(fields, dict):
        raise TypeError("Enter the story workspace details.")
    if action == "save_story":
        title = text(fields.get("title"), "a story name", 160, True)
        style = fields.get("format")
        if style not in FORMATS:
            raise ValueError("Choose Fiction, Script, or Game narrative.")
        return {
            **(story or {"scenes": [], "facts": []}),
            "title": title,
            "format": style,
        }
    if story is None:
        raise ValueError("Save the story workspace first.")
    if action == "add_scene":
        _scene(story, fields)
    elif action == "save_story_fact":
        _fact(story, fields)
    elif action == "set_story_canon":
        fact = _find(story["facts"], fields.get("fact"), "story reference")
        approved = fields.get("approved")
        if type(approved) is not bool:
            raise ValueError("Choose whether to approve this reference as canon.")
        fact["approved"] = (fact["approved"] or now()) if approved else ""
    elif action in {"rename_scene", "move_scene"}:
        scene = _find(story["scenes"], fields.get("scene"), "scene")
        if action == "rename_scene":
            scene["title"] = text(fields.get("title"), "a scene name", 160, True)
        else:
            shift = fields.get("shift")
            if type(shift) is not int or shift not in {-1, 1}:
                raise ValueError("Choose which direction to move this scene.")
            before = story["scenes"].index(scene)
            after = before + shift
            if 0 <= after < len(story["scenes"]):
                story["scenes"][before], story["scenes"][after] = (
                    story["scenes"][after],
                    scene,
                )
    else:
        _branch_action(story, action, fields)
    return story


def _branch_action(story, action, fields):
    scene, branch = scene_and_branch(story, fields.get("scene"), fields.get("branch"))
    if action in {"fork_scene", "generated_scene"}:
        if len(scene["branches"]) >= 30:
            raise ValueError("This scene already has 30 alternatives.")
        title = text(fields.get("title"), "a branch name", 160, True)
        body = scene_text(fields.get("body", branch["body"]))
        references = _refs(story, fields.get("references", branch["references"]))
        scene["branches"].append(
            _branch(
                title,
                body,
                references,
                parent=branch["id"],
                origin="local model" if action == "generated_scene" else "author",
            )
        )
    elif action == "save_scene_branch":
        title = text(fields.get("title"), "a branch name", 160, True)
        body = scene_text(fields.get("body"))
        references = [row["id"] for row in _refs(story, fields.get("references", []))]
        if (title, body, references) != (
            branch["title"],
            branch["body"],
            branch["references"],
        ):
            if body != branch["body"]:
                branch["edited"] = True
            branch.update(title=title, body=body, references=references, saved=now())
    elif action == "choose_scene_branch":
        scene["chosen"] = branch["id"]
    elif action in {"review_scene", "dismiss_continuity"}:
        if action == "review_scene":
            save_review(story, branch)
        else:
            review = branch["review"]
            key = fields.get("finding")
            if (
                not review
                or _review_key(story, branch) != review["key"]
                or not any(row["id"] == key for row in review["findings"])
            ):
                raise ValueError(
                    "Review this branch before dismissing a continuity concern."
                )
            if key not in branch["dismissed"]:
                branch["dismissed"].append(key)
    else:
        raise ValueError("Choose a story action.")


def annotated(story):
    return {
        **story,
        "scenes": [
            {
                **scene,
                "branches": [
                    {
                        **branch,
                        "review_current": bool(
                            branch["review"]
                            and _review_key(story, branch) == branch["review"]["key"]
                        ),
                    }
                    for branch in scene["branches"]
                ],
            }
            for scene in story["scenes"]
        ],
    }


def save_review(story, branch, local_output=None):
    findings = {row["id"]: row for row in _deterministic(story, branch)}
    checked = "Passage checks"
    if local_output is not None:
        checked = "Passage checks and local suggestions"
        approved = {
            fact["id"]: fact
            for fact in _refs(story, branch["references"])
            if fact["approved"]
        }
        try:
            proposal = json.loads(local_output)
            if not isinstance(proposal, dict) or not isinstance(
                proposal.get("concerns"), list
            ):
                raise TypeError("Use a list of continuity suggestions.")
            for row in proposal["concerns"][:30]:
                if not isinstance(row, dict):
                    continue
                identity, quote = row.get("fact"), row.get("passage")
                if (
                    not isinstance(identity, str)
                    or not isinstance(quote, str)
                    or not 12 <= len(quote) <= 600
                ):
                    continue
                fact = approved.get(identity)
                if fact is None or quote not in branch["body"]:
                    continue
                description = "The local model suggested comparing this exact scene passage with the approved fact."
                item = _finding(branch, fact, quote, description, True)
                findings.setdefault(item["id"], item)
        except (ValueError, TypeError):
            checked = (
                "Passage checks. The local model did not return a readable review."
            )
    branch["review"] = {
        "checked": now(),
        "key": _review_key(story, branch),
        "method": checked,
        "findings": list(findings.values())[:30],
    }


def review_request(story, fields, model):
    _, branch = scene_and_branch(story, fields.get("scene"), fields.get("branch"))
    facts = [
        {"id": fact["id"], "name": fact["name"], "text": fact["claim"]}
        for fact in _refs(story, branch["references"])
        if fact["approved"]
    ]
    if not branch["body"] or not facts:
        raise ValueError(
            "Save scene text and select approved references before asking the local model to review."
        )
    return {
        "model": model,
        "stream": False,
        "think": False,
        "format": "json",
        "system": "Find possible contradictions between the supplied fictional scene and approved facts. "
        'Return {"concerns":[{"fact":"exact ID","passage":"exact scene quote"}]}. '
        "Use verbatim quotes from the scene only. Return an empty list if none.",
        "prompt": json.dumps(
            {"scene": branch["body"], "approved_facts": facts}, ensure_ascii=False
        ),
        "options": {"temperature": 0, "num_predict": 320},
    }


def generation(story, fields, model):
    scene, branch = scene_and_branch(story, fields.get("scene"), fields.get("branch"))
    if len(scene["branches"]) >= 30:
        raise ValueError("This scene already has 30 alternatives.")
    title = text(fields.get("title"), "a branch name", 160, True)
    guidance = text(fields.get("guidance"), "drafting instructions", 1600, True)
    references = _refs(story, fields.get("references", []))
    context = {
        "writing_format": FORMATS[story["format"]],
        "scene": scene["title"],
        "selected_branch": branch["body"],
        "selected_references": [
            {
                "name": fact["name"],
                "text": fact["claim"],
                "status": "approved canon"
                if fact["approved"]
                else "unapproved suggestion",
            }
            for fact in references
        ],
        "author_instruction": guidance,
    }
    payload = {
        "model": model,
        "stream": False,
        "think": False,
        "system": "Write only the requested fictional scene, using the selected branch and references. "
        "Preserve approved story facts. Suggestions are optional. New details remain inventions. "
        "Use script or game dialogue formatting when requested. Do not describe the drafting process.",
        "prompt": json.dumps(context, ensure_ascii=False),
        "options": {"temperature": 0.6, "num_predict": 480},
    }
    return payload, {
        "title": title,
        "scene": scene["id"],
        "branch": branch["id"],
        "references": [fact["id"] for fact in references],
    }


def export(story):
    lines = ["# " + story["title"]]
    for scene in story["scenes"]:
        branch = _find(scene["branches"], scene["chosen"], "chosen scene branch")
        lines.extend(["## " + scene["title"], branch["body"]])
    return "\n\n".join(lines) + "\n"
