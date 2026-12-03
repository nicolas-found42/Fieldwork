"""Allocate grounded statements across an output before rendering its sections."""

import re

PLANNED_KINDS = {"deck", "white_paper", "messaging", "crm_note"}
THREE_SLIDES = re.compile(r"\b(?:three|3)[\s-]+slides?\b", re.IGNORECASE)
PROBLEM_FIRST = re.compile(
    r"\b(?:open|start|begin|lead)\s+with\b[^.!?]{0,70}\b"
    r"(?:problem|pain point|current workflow|current challenge)\b|"
    r"\b(?:open|start|begin|lead)\s+with\s+(?:what goes wrong|what causes|why\b"
    r"[^.!?]{0,48}\b(?:miss(?:ing|es|ed)?|lost|loses?|fails?|breaks?|stalls?|slow))\b|"
    r"\b(?:problem|pain point|current challenge)[\s-]+first\b",
    re.IGNORECASE,
)
WALKTHROUGH_REQUEST = re.compile(r"\bwalk[\s-]*through\b", re.IGNORECASE)
SHORT_WALKTHROUGH = re.compile(
    r"\b(?:brief|short|compact|concise|quick)\b[^.!?]{0,20}\bwalk[\s-]*through\b",
    re.IGNORECASE,
)
DEMO_PREPARATION = re.compile(
    r"\b(?:for|during|in) the (?:demo(?:nstration)?|walk[\s-]*through|exercise)\b"
    r"[^.!?]{0,70}\b(?:give|use|prepare|start|set up|take|choose|select|lay out|assign)\b",
    re.IGNORECASE,
)
DEMO_STEP = re.compile(
    r"^(?:then|next|finally) (?:show|open|scan|look up|check|record|share|select|compare|"
    r"display|read|repeat|mark|send)\b|"
    r"\b(?:mark(?:s|ed)?|log(?:s|ged)?|record(?:s|ed)?|set(?:s)?)\b[^.!?]{0,50}"
    r"\b(?:one|first)\b[^.!?]{0,40}\b(?:other|second)\b",
    re.IGNORECASE,
)
CAUSE_DETAIL = re.compile(
    r"\b(?:come(?:s)? back|returned|stored|packed|mixed|grouped|stacked|filed)\b"
    r"[^.!?]{0,45}\b(?:together|mixed|in the same|without)\b|"
    r"\b(?:labels?|forms?|records?|tags?)\b[^.!?]{0,24}\b(?:say|show|list|give)s? only\b",
    re.IGNORECASE,
)
OBSERVED_OBSTACLE = re.compile(
    r"\b(?:cannot|can['’]t|are unable to|has no way to)\s+"
    r"(?:tell|find|identify|see|trace|distinguish|locate|track)\b",
    re.IGNORECASE,
)
POSITIONING_DEFINITION = re.compile(
    r"^.{1,85}\b(?:means|serves as|provides?|gives?|offers?)\s+(?!up\b|away\b)"
    r"[^.?!]{5,180}$",
    re.IGNORECASE,
)
POSITIONING_HOW = re.compile(
    r"\b(?:visible|searchable|accessible|at a glance|in one place|"
    r"next to|near|beside|within reach|directly from)\b",
    re.IGNORECASE,
)
OPERATING_HOURS = re.compile(
    r"\b(?:set|pick|choose|decide|control|schedule|publish|confirm)s?\b[^.!?]{0,38}\b"
    r"(?:hours|shift(?:s)?|times?|staffing|schedule)\b",
    re.IGNORECASE,
)
ASSISTANCE = re.compile(
    r"\b(?:staff|team|agent|rep|employee|associate|operator)\w*\b[^.!?]{0,75}\b"
    r"(?:help|assistance|assist|accommodat\w*|support)\b",
    re.IGNORECASE,
)
PROOF_ACTIONS = {
    "verification": re.compile(
        r"\b(?:check|match|confirm|validate|verify)\w*\b", re.IGNORECASE
    ),
    "hours": OPERATING_HOURS,
    "payments": re.compile(r"\b(?:pay(?:s|ing|ment)?|paid|charges?)\b", re.IGNORECASE),
    "assistance": ASSISTANCE,
}
PROOF_FUNCTION_WORDS = frozenset(
    [
        "after",
        "also",
        "are",
        "before",
        "can",
        "does",
        "each",
        "every",
        "from",
        "have",
        "into",
        "just",
        "more",
        "must",
        "needs",
        "only",
        "remains",
        "required",
        "should",
        "still",
        "than",
        "that",
        "their",
        "then",
        "they",
        "this",
        "when",
        "while",
        "with",
        "will",
        "would",
    ]
)
NON_ACTIONABLE_CRITIC = re.compile(
    r"^(?:the )?local (?:model|(?:section )?critic(?:s|ique)?)\b[^.]*"
    r"\b(?:unavailable|invalid rubric|deadline|failed to respond|reserve time)\b",
    re.IGNORECASE,
)
DECISION_BRIEF = re.compile(
    r"\bdecision (?:brief|memo|one.pager)\b|"
    r"\b(?:what (?:we|the team) (?:would )?need|what (?:is )?required|what (?:must|would) happen)"
    r"\b[^.!?]{0,45}\b(?:before|to decide|for approval)\b|"
    r"\b(?:pass\s*[/–-]\s*fail|approval criteria|go\s*[/–-]\s*no.go)\b",
    re.IGNORECASE,
)
BRIEF_TRIAL_REQUEST = re.compile(
    r"\b(?:tryout|trial|pilot|mock|test|evaluation|dry.run)\b", re.IGNORECASE
)
BRIEF_TRIAL_ROLES = (
    (
        "tryout authorization",
        "Context",
        r"\b(?:can|may|is authorized to|is allowed to) (?:set up|configure|install|run|start|conduct|deploy)\b[^.?!]{5,125}\b(?:at|from|through|between|for|until)\b",
    ),
    (
        "tryout data boundary",
        "Context",
        r"\b(?:mock|synthetic|dummy|practice|sample)\s+[^.?!]{2,80}\bonly\b|\bonly (?:mock|synthetic|dummy|practice|sample)\b",
    ),
    (
        "out-of-scope uses",
        "Context",
        r"\b(?:outside (?:this|the) (?:decision|tryout|trial|pilot|test)|(?:is|are|remain) out of scope)\b",
    ),
    (
        "tryout operating steps",
        "Discussion",
        r"\b(?:can|may) (?:move|advance|route) (?:mock|synthetic|sample|practice|test|dummy)\b[^.?!]{3,70}\bthrough\b[^.?!]{3,85}\band\b",
    ),
    (
        "existing procedure",
        "Discussion",
        r"^Keep (?:the |an? )?existing\b[^.?!]{3,95}\b(?:in use|in place|active|unchanged)\b",
    ),
    (
        "measurement owner",
        "Discussion",
        r"^(?:I(?: will|['’]ll)|[A-Z][\w'’-]+(?: [A-Z][\w'’-]+){0,2} will) (?:tally|count|record|log|measure|track)\b[^.?!]{4,105}",
    ),
    (
        "error definition",
        "Discussion",
        r"^(?:a|an)\s+[^.?!]{2,64}\berror\b\s+(?:is|means|occurs|counts)\b[^.?!]{4,125}",
    ),
    (
        "unestablished target",
        "Discussion",
        r"\b(?:not set|nor set|no (?:agreed |set |defined )?|never set)\b[^.?!]{0,45}\b(?:target|threshold)\b",
    ),
    (
        "conditional later decision",
        "Next step",
        r"\b(?:can|may) decide whether to (?:allow|approve|authorize|permit)\b[^.?!]{4,130}\bonly after\b",
    ),
    (
        "decision prerequisites",
        "Next step",
        r"^The decision at the\b[^.?!]{4,58}\brequires\b[^.?!]{4,175}",
    ),
)
BRIEF_TRIAL_ROLES = tuple(
    (category, heading, re.compile(pattern, re.IGNORECASE))
    for category, heading, pattern in BRIEF_TRIAL_ROLES
)


def brief_trial_requirement(text, request, *, owner):
    if not BRIEF_TRIAL_REQUEST.search(request):
        return None
    for category, heading, pattern in BRIEF_TRIAL_ROLES:
        if category == "measurement owner" and not owner:
            continue
        if pattern.search(text) and not text.endswith("?"):
            return category, heading
    return None


def brief_decision_requirements(rows):
    """Keep a split conditional decision together with its own prerequisites."""
    first = {}
    prerequisites = []
    for row in rows:
        if row["category"] == "decision prerequisites":
            prerequisites.append(row)
        else:
            first.setdefault(row["category"], row)
    if (decision := first.get("conditional later decision")) and decision[
        "text"
    ].endswith("only after receiving the required evidence."):
        event = decision["text"].split(",", 1)[0].removeprefix("At the ")
        matching = next(
            (
                row
                for row in prerequisites
                if row["source_id"] == decision["source_id"]
                and row["text"].startswith(f"The decision at the {event} requires ")
            ),
            None,
        )
        if matching:
            first["decision prerequisites"] = matching
        else:
            del first["conditional later decision"]
    return first


ROLE_SIGNALS = {
    "audience": r"\b(?:audience|intended (?:readers?|for)|written for|designed for|buyers?|decision.makers?|primary users?|users? (?:include|are)|speak to|message (?:targets|is for))\b",
    "opportunity": r"\b(?:objective|goal|opportunity|decision|proposal|purpose|problem|reason|aims? to|evaluation)\b",
    "workflow": r"\b(?:baseline|current(?:ly)?|today|existing|manual(?:ly)?|as.is|usual(?:ly)?|each shift|every day|routine|shared folder|already (?:in|use|handle)|now (?:use|handle))\b",
    "problem": r"\b(?:problems?|difficult\w*|errors?|wrong|mismatch\w*|bottlenecks?|slow\w*|delays?|gaps?|duplicat\w*|los(?:e|es|ing|t)|loss(?:es)?|miss(?:es|ed|ing)?|misplac\w*|fail(?:s|ed|ing)?|omit(?:s|ted|ting)?|skips?|skip(?:ped|ping)|drop(?:s|ped|ping)?|inconsistent|rework|wait\w*|friction|(?:receives?|uses?|opens?|loads?) (?:an? |the )?(?:earlier|outdated|older|stale)|(?:versions?|copies) look (?:final|the same|identical))\b",
    "approach": r"\b(?:scope|pilot|trial|test|demonstration|procedure|proposed|approach|controlled|prototype|exercise|practice|selected|limited|excludes?)\b",
    "positioning": r"\b(?:position(?:ing)?|value proposition|designed to|purpose|helps?|benefit|offer\w*|intended to)\b",
    "proof": r"\b(?:observed|demonstrated|tested|shows?|records?|tracks?|labels?|checks?|routes?|flags?|reports?|rejects?|prevents?|filters?|allows?|captures?|identifies|displays?|lists?|can|verified|measured|passes?|follows?|preserves?|supports?|retains?|requires?)\b",
    "safeguard": r"\b(?:safeguards?|guardrails?|controls?|reviews?|inspect\w*|constraints?|approval|limits?|segregat\w*|verifi\w*|requires?|retains?|keeps?|stays?|remain\w*|sign.off|cannot|only)\b",
    "objection": r"\b(?:objections?|concerns?|worried|question|hesitat\w*|risk|what happens|what if)\b",
    "evaluation": r"\b(?:baseline|metrics?|measurements?|measured|criteria|test results?|targets?|comparison|compare|evidence|evaluat\w*)\b",
    "evidence collection": r"\b(?:will|would|should|can|agreed to|plan(?:s)? to) (?:record|measure|track|count|sample|verify|log|compare|observe)\b|^(?:record|measure|track|count|sample|verify|log|compare|observe)\b",
    "comparison design": r"\b(?:before and after|against the baseline|compared? (?:with|against|before)|proposed comparison|control group|comparison uses)\b",
    "evaluation status": r"\b(?:no (?:results|findings|measurements) (?:are|were|have been)|(?:has|have|had) not (?:yet )?(?:generated|reported|produced|shown|yielded|collected) (?:any )?(?:results|findings|outcomes|measurements)|(?:results|findings|outcomes|measurements) (?:are|remain) (?:pending|unavailable|unreported))\b",
    "commercial readiness": r"\b(?:commercial rollout|approved quote|pre.sales|discovery stage|in discovery|rollout has not)\b",
    "status": r"\b(?:stage|pipeline|qualification|discovery|evaluation|negotiation|deal status|opportunity status)\b",
    "owner": r"\b(?:owns?|owned|owner|responsible|contact|leads?|assigned|sponsor|account manager)\b",
    "decision": r"\b(?:approved|approval|decided|decision|confirmed|declined|accepted|agreed|confirmed)\b",
    "decision gate": r"\b(?:(?:approval|authorization|permission|sign.off) (?:is required|is needed|must be recorded)|must (?:each |both )?(?:approve|authorize|sign off)|(?:must review|need (?:that|this|the) (?:review|approval))\b[^.!?]{0,38}\bbefore|(?:only |not )?(?:start|begin|launch|publish) (?:until|after)|(?:required|needed) before\b)",
    "decision ask": r"\b(?:ask (?:me|us|the team|the audience) (?:(?:who|which|whether|what)(?: (?:should|can|will))?|to (?:name|nominate|appoint|choose|select))|(?:decides?|chooses?|determine|select) (?:who|which|whether)|(?:who|which role) should (?:act|approve|serve|review|own))\b",
    "next": r"\b(?:next|pending|awaiting|waiting|follow.up|still|unresolved|need to|to be confirmed|not yet|(?:will|shall) (?:send|share|confirm|review|arrange|collect|check|schedule|decide|choose|approve|assess))\b",
}
ROLE_SIGNALS = {
    role: re.compile(pattern, re.IGNORECASE) for role, pattern in ROLE_SIGNALS.items()
}
SECTION_ROLES = {
    "Audience": ("audience", "owner"),
    "Positioning": ("positioning", "opportunity", "approach"),
    "Proof points": ("proof", "safeguard", "evaluation"),
    "Objection response": ("safeguard", "proof", "objection"),
    "Opportunity": ("opportunity", "audience", "decision"),
    "Current workflow": ("workflow", "problem"),
    "Proposed approach": ("approach", "safeguard", "proof"),
    "Evidence to collect": ("evidence collection", "evaluation", "proof"),
    "Summary": ("opportunity", "decision", "positioning"),
    "Problem": ("problem", "workflow"),
    "Approach": ("approach", "safeguard", "proof"),
    "Evaluation": ("evaluation", "proof"),
    "Account update": ("status", "decision", "owner"),
    "Context": ("decision", "opportunity", "problem"),
    "Discussion": ("evaluation", "safeguard", "approach"),
    "Next step": ("next", "owner", "decision"),
    "Next steps": ("decision gate", "decision ask", "next"),
}
ASK = re.compile(
    r"\b(?:ask(?:s|ed)|question is|question about|question came up|wants? to know)\b",
    re.IGNORECASE,
)
EDITORIAL_LEAD = re.compile(
    r"^(?:describe|show|explain|highlight|put|label|mention)\b", re.IGNORECASE
)
PRESENTER_CUE = re.compile(
    r"^(?:open by|show|explain|walk through|point out|demonstrate|use the example)\b",
    re.IGNORECASE,
)
PROCEDURE_LEAD = re.compile(
    r"^(?:scan|compare|flag|check|test|add|record|count|run|use|demonstrate|verify|walk through)\b",
    re.IGNORECASE,
)
PROCESS_SEQUENCE = re.compile(
    r"\b(?:open|check|scan|compare|record|send|share|forward|submit|approve)\b",
    re.IGNORECASE,
)
OBJECTION_SAFEGUARD = re.compile(
    r"\b(?:keep|keeps|retain|continues?|remains?|stays?)\b[^.?!]{0,72}\b(?:in place|unchanged|in effect|sign.off|approval|review|control)|"
    r"\b(?:does not|will not|won['’]t) (?:replace|remove|skip|change)\b",
    re.IGNORECASE,
)
TOPIC = re.compile(r"\b[^\W\d_]{4,}\b", re.UNICODE)
NO_PROOF = re.compile(
    r"\b(?:no (?:measured |observed )?(?:data|results|measurements|outcomes)|"
    r"no (?:data|measurements|results) (?:are|were|have been)|"
    r"(?:has|have|had) not (?:yet )?(?:measured|verified|observed|recorded))\b",
    re.IGNORECASE,
)
COPY_INSTRUCTION = re.compile(
    r"^(?:(?:the )?(?:first )?draft should|avoid (?:making |any )?|"
    r"if asked\b[^.!?]{0,80}\b(?:say|tell|answer))\b",
    re.IGNORECASE,
)
PRESERVED_CONTROL = re.compile(
    r"\b(?:still needs?|still requires?|keep\b[^.!?]{0,60}\b(?:control|approval|review)|"
    r"(?:cannot|does not|do not|won['’]t) (?:change|grant|replace|bypass|remove|override)|"
    r"(?:confirmed|approved|published) (?:by|only by))\b",
    re.IGNORECASE,
)
BOUNDED_CAPABILITY = re.compile(
    r"\b(?:can|may|allows?|supports?)\b[^.!?]{0,52}\b(?:only|within|limited to)\b",
    re.IGNORECASE,
)


def planned(kind, request):
    return kind in PLANNED_KINDS or (
        kind == "brief" and bool(DECISION_BRIEF.search(request))
    )


def deck_headings(request, *, collect_evidence):
    headings = ("Current workflow", "Proposed approach", "Next steps")
    problem_first = bool(PROBLEM_FIRST.search(request))
    if THREE_SLIDES.search(request) or (
        problem_first and SHORT_WALKTHROUGH.search(request)
    ):
        return headings
    if collect_evidence:
        headings = (*headings[:-1], "Evidence to collect", headings[-1])
    if problem_first:
        return (headings[0], "Opportunity", *headings[1:])
    return ("Opportunity", *headings)


def revision_score(critics):
    """Compare concrete rubric defects without editing to fix a model outage."""
    failures = {
        row.get("criterion", ""): sum(
            not NON_ACTIONABLE_CRITIC.search(issue) for issue in row.get("issues", ())
        )
        for row in critics
        if not row.get("passed")
    }
    return (
        failures.get("Factual accuracy", 0) + failures.get("Audience fit", 0),
        sum(failures.values()),
    )


def verified_revision(previous, current):
    prior_criteria = {
        row.get("criterion") for row in previous if revision_score([row])[1]
    }
    checked = {
        row.get("criterion")
        for row in current
        if row.get("passed") or revision_score([row])[1]
    }
    return prior_criteria <= checked and revision_score(current) <= revision_score(
        previous
    )


def roles(statement):
    matches = {
        name for name, pattern in ROLE_SIGNALS.items() if pattern.search(statement)
    }
    if OBSERVED_OBSTACLE.search(statement):
        matches.add("problem")
    if CAUSE_DETAIL.search(statement):
        matches.add("workflow cause")
    if DEMO_PREPARATION.search(statement) or DEMO_STEP.search(statement):
        matches.add("demo step")
    return matches


def deck_requirement(text, request):
    matches = roles(text)
    if "decision ask" in matches:
        return "review choice", "Next steps"
    if "decision gate" in matches:
        return "review gate", "Next steps"
    if (
        PROBLEM_FIRST.search(request)
        and "problem" in matches
        and "evidence collection" not in matches
    ):
        return "workflow problem", "Current workflow"
    if PROBLEM_FIRST.search(request) and "workflow cause" in matches:
        return "workflow cause", "Current workflow"
    if WALKTHROUGH_REQUEST.search(request) and "demo step" in matches:
        return "walkthrough step", "Proposed approach"
    return None


def proof_overlap(left, right):
    """Keep paraphrases of the same check or operating rule out of one proof list."""
    left_terms, right_terms = (
        {word.removesuffix("s") for word in TOPIC.findall(text.casefold())}
        - PROOF_FUNCTION_WORDS
        for text in (left, right)
    )
    shared = left_terms & right_terms
    if len(shared) < 2:
        return False
    if len(shared) * 3 >= len(left_terms | right_terms) * 2:
        return True
    return any(
        pattern.search(left) and pattern.search(right)
        for pattern in PROOF_ACTIONS.values()
    )


def rank(heading, row):
    matches = set(row["roles"])
    base = max(
        (n for n, role in zip((9, 6, 3), SECTION_ROLES[heading]) if role in matches),
        default=0,
    )
    question = row["question"]
    if heading in ("Positioning", "Proof points", "Objection response") and (
        COPY_INSTRUCTION.match(row["text"]) or NO_PROOF.search(row["text"])
    ):
        return -1
    if (
        heading
        in (
            "Audience",
            "Positioning",
            "Proof points",
            "Current workflow",
            "Proposed approach",
            "Approach",
            "Evaluation",
            "Evidence to collect",
        )
        and question
    ):
        return -1
    if heading == "Objection response" and question:
        return 1
    if heading == "Objection response" and OBJECTION_SAFEGUARD.search(row["text"]):
        return 13
    if heading == "Objection response" and ASSISTANCE.search(row["text"]):
        return 11
    if heading == "Proof points" and base and "audience" in matches:
        return 0
    if heading == "Proof points" and PRESERVED_CONTROL.search(row["text"]):
        return 13
    if heading == "Positioning" and "audience" in matches:
        return -1
    if heading == "Positioning" and POSITIONING_DEFINITION.search(
        row["text"].rstrip(".")
    ):
        return (
            16
            if re.search(r"\b(?:means|serves as)\b", row["text"], re.IGNORECASE)
            else 15
        )
    if heading == "Proof points" and OPERATING_HOURS.search(row["text"]):
        return 12
    if heading == "Positioning" and "approach" in matches and "proof" in matches:
        return 10
    if heading == "Positioning" and BOUNDED_CAPABILITY.search(row["text"]):
        return 8
    if heading in ("Current workflow", "Problem") and (
        EDITORIAL_LEAD.match(row["text"])
        or PROCEDURE_LEAD.match(row["text"])
        or "evidence collection" in matches
        or "approach" in matches
        and not ({"workflow", "problem"} & matches)
    ):
        return 0
    if heading in ("Approach", "Proposed approach") and row["is_scope_limit"]:
        return 8
    if (
        heading in ("Approach", "Proposed approach")
        and PRESENTER_CUE.match(row["text"])
        and not PROCEDURE_LEAD.match(row["text"])
    ):
        return 0
    if heading == "Opportunity" and (
        EDITORIAL_LEAD.match(row["text"]) or PRESENTER_CUE.match(row["text"])
    ):
        return 0
    if (
        heading in ("Approach", "Proposed approach")
        and PROCEDURE_LEAD.match(row["text"])
        and "evidence collection" not in matches
    ):
        return 10
    if (
        heading in ("Approach", "Proposed approach")
        and "next" in matches
        and "approach" not in matches
    ):
        return 0
    if heading == "Current workflow" and "problem" in matches:
        return 12
    if heading == "Current workflow" and "workflow cause" in matches:
        return 11
    if heading == "Proposed approach" and "demo step" in matches:
        return 12
    if (
        heading == "Next steps"
        and {
            "decision ask",
            "decision gate",
        }
        & matches
    ):
        return 12
    if heading == "Evaluation":
        if "comparison design" in matches:
            return 13
        if "evidence collection" in matches:
            return 12
        if "evaluation status" in matches:
            return 11
    if (
        heading == "Summary"
        and {"evaluation status", "evidence collection", "comparison design"} & matches
    ):
        return -1
    if heading == "Opportunity" and "commercial readiness" in matches:
        return max(base, 6)
    if heading == "Audience" and "audience" in matches:
        return 12
    if heading == "Next step" and question:
        return base + 6
    return base


def speaker_rank(heading, row):
    matches = set(row["roles"])
    score = rank(heading, row)
    if (
        heading == "Proposed approach"
        and len(set(PROCESS_SEQUENCE.findall(row["text"].casefold()))) >= 2
    ):
        return 15
    if (
        heading == "Current workflow"
        and {"problem", "workflow"} & matches
        and PRESENTER_CUE.match(row["text"])
    ):
        return 12
    if (
        heading == "Proposed approach"
        and {"approach", "proof"} & matches
        and "problem" not in matches
        and PRESENTER_CUE.match(row["text"])
    ):
        return 13
    if heading == "Opportunity" and "commercial readiness" in matches:
        return 10
    return score


def describe(statement):
    return roles(statement), bool(
        ASK.search(statement) or statement.rstrip('”"').endswith("?")
    )


def allocations(
    kind, headings, statements, selected, requirements, proof_count, *, request=""
):
    """Keep requirements, then distribute distinct support across multiple headings."""
    table = {row["id"]: row for row in statements}
    required = {heading: [] for heading in headings}
    for requirement in requirements:
        if requirement["heading"] in required:
            match = next(
                (
                    row["id"]
                    for row in statements
                    if (row["source_id"], row["text"])
                    == (requirement["source_id"], requirement["text"])
                ),
                None,
            )
            if match is not None:
                required[requirement["heading"]].append(match)
    used = set()
    result = {heading: {"statements": []} for heading in headings}

    def take(heading, identity):
        if identity not in used:
            used.add(identity)
            result[heading]["statements"].append(identity)

    for heading, identities in required.items():
        for identity in identities:
            take(heading, identity)
    ranks = {
        heading: {
            identity: 0
            if heading == "Next steps"
            and "Evidence to collect" in headings
            and "evidence collection" in row["roles"]
            else max(10, rank(heading, row))
            if kind == "deck"
            and heading == "Proposed approach"
            and "Evidence to collect" not in headings
            and "evidence collection" in row["roles"]
            else rank(heading, row)
            for identity, row in table.items()
        }
        for heading in headings
    }
    strict = {
        "Audience",
        "Problem",
        "Objection response",
        "Proof points",
        "Next steps",
        "Current workflow",
        "Evidence to collect",
    }
    ordered = sorted(
        headings,
        key=lambda heading: (
            heading != "Objection response",
            not (
                kind == "messaging"
                and heading == "Positioning"
                and any(score >= 8 for score in ranks[heading].values())
            ),
            not (
                heading == "Current workflow"
                and any(score >= 12 for score in ranks[heading].values())
            ),
            sum(score >= 6 for score in ranks[heading].values()) == 0,
            sum(score >= 6 for score in ranks[heading].values()),
            headings.index(heading),
        ),
    )
    for heading in ordered:
        weights = ranks[heading]
        minimum = proof_count if heading == "Proof points" else 1
        target = max(
            minimum,
            2 if heading in ("Proposed approach", "Approach", "Account update") else 1,
        )
        if heading in ("Approach", "Proposed approach"):
            target = min(6, max(target, len(required[heading]) + 1))
        elif (
            kind == "deck"
            and heading == "Current workflow"
            and any("problem" in row["roles"] for row in statements)
        ) or (
            kind == "deck"
            and heading == "Next steps"
            and any(
                {"decision gate", "decision ask"} & set(row["roles"])
                for row in statements
            )
        ):
            target = max(target, 2)
        elif kind == "white_paper" and heading == "Evaluation":
            target = max(target, min(3, 2 + len(required[heading])))
        elif heading == "Objection response" and required[heading]:
            target = min(3, len(required[heading]) + 1)
        elif kind == "crm_note" and required[heading]:
            target = min(4, max(target, len(required[heading]) + 1))
        elif kind == "brief":
            target = max(1, len(required[heading]))
        desired = selected.get(heading, {}).get("statements", [])
        available = [
            identity
            for identity, score in weights.items()
            if identity not in used and score >= 0
        ]
        available.sort(
            key=lambda identity: (-weights[identity], identity not in desired, identity)
        )
        qualified = [identity for identity in available if weights[identity] >= 3]
        if heading == "Objection response":
            concerns = [
                row for row in statements if row["question"] and rank(heading, row) == 1
            ]
            terms = {
                word
                for concern in concerns
                for word in TOPIC.findall(concern["text"].casefold())
            }
            request_concern = re.search(
                r"\b(?:worr(?:y|ies|ied)|concern(?:ed)?|hesitat\w*|question)\b([^.!?]{0,180})",
                request,
                re.IGNORECASE,
            )
            if request_concern:
                terms.update(TOPIC.findall(request_concern[1].casefold()))
            qualified.sort(
                key=lambda identity: (
                    not (
                        OBJECTION_SAFEGUARD.search(table[identity]["text"])
                        or ASSISTANCE.search(table[identity]["text"])
                        or PRESERVED_CONTROL.search(table[identity]["text"])
                    ),
                    -len(
                        terms & set(TOPIC.findall(table[identity]["text"].casefold()))
                    ),
                    -weights[identity],
                    identity not in desired,
                )
            )
        candidates = qualified or (
            [] if heading in strict or required[heading] else available
        )
        for identity in candidates:
            if len(result[heading]["statements"]) >= target:
                break
            if heading == "Proof points" and any(
                proof_overlap(table[identity]["text"], table[earlier]["text"])
                for earlier in result[heading]["statements"]
            ):
                continue
            take(heading, identity)
        if heading == "Positioning" and len(result[heading]["statements"]) == 1:
            lead = table[result[heading]["statements"][0]]["text"].casefold()
            core_terms = set(TOPIC.findall(lead)) - PROOF_FUNCTION_WORDS
            core_benefits = set(POSITIONING_HOW.findall(lead))
            for identity in qualified:
                text = table[identity]["text"].casefold()
                if (
                    identity not in used
                    and POSITIONING_DEFINITION.search(text.rstrip("."))
                    and set(POSITIONING_HOW.findall(text)) - core_benefits
                    and len(core_terms & set(TOPIC.findall(text))) >= 2
                ):
                    take(heading, identity)
                    break
        if heading == "Objection response" and result[heading]["statements"]:
            response = table[result[heading]["statements"][0]]
            if re.search(
                r"\b(?:that control|that decision|it stays)\b",
                response["text"],
                re.IGNORECASE,
            ):
                concern = max(
                    (
                        row["id"]
                        for row in concerns
                        if row["source_id"] == response["source_id"]
                        and row["id"] < response["id"]
                        and not COPY_INSTRUCTION.match(row["text"])
                        and row["id"] not in used
                    ),
                    default=None,
                )
                if concern is not None:
                    take(heading, concern)
                    result[heading]["statements"].insert(
                        0, result[heading]["statements"].pop()
                    )
        if kind == "deck" and heading == "Next steps":
            result[heading]["statements"].sort(
                key=lambda identity: "decision ask" not in table[identity]["roles"]
            )
        if kind == "deck" and heading == "Current workflow":
            result[heading]["statements"].sort(
                key=lambda identity: "problem" not in table[identity]["roles"]
            )
    if kind == "deck":
        for heading in headings:
            lead = result[heading]["statements"]
            scores = {
                identity: speaker_rank(heading, row) for identity, row in table.items()
            }
            available = [
                identity
                for identity, score in scores.items()
                if identity not in used and score >= 6
            ]
            preferred = selected.get(heading, {}).get("speaker_note")
            note = (
                min(
                    available,
                    key=lambda identity: (
                        -scores[identity],
                        identity != preferred,
                        identity,
                    ),
                    default=0,
                )
                if lead
                else 0
            )
            if not note:
                extra = [
                    identity
                    for identity in lead[1:]
                    if identity not in required[heading]
                ]
                note = max(extra, key=lambda identity: scores[identity], default=0)
                if note:
                    lead.remove(note)
            if note:
                used.add(note)
            result[heading]["speaker_note"] = note
    return result
