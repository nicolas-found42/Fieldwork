"""Persisted, local lexical and sparse vector retrieval with a wikilink reranker."""

import hashlib
import json
import math
import re
from collections import Counter, defaultdict

STOP_WORDS = {
    "a",
    "about",
    "an",
    "am",
    "and",
    "are",
    "as",
    "at",
    "be",
    "can",
    "could",
    "did",
    "do",
    "does",
    "for",
    "from",
    "have",
    "how",
    "i",
    "in",
    "is",
    "it",
    "know",
    "me",
    "my",
    "no",
    "not",
    "of",
    "on",
    "or",
    "please",
    "she",
    "show",
    "so",
    "than",
    "that",
    "the",
    "their",
    "them",
    "these",
    "they",
    "this",
    "to",
    "was",
    "we",
    "were",
    "what",
    "when",
    "where",
    "which",
    "who",
    "will",
    "with",
    "would",
    "you",
    "your",
}
CONCEPTS = {
    synonym: concept
    for concept, alternatives in {
        "appointment": "appointment call calendar meeting schedule reschedule",
        "finance": "budget commercial cost price pricing quote rebate terms",
        "review": "review evaluation feedback assess assessment",
        "trial": "trial pilot prototype test testing evaluate",
        "handoff": "handoff handover transfer transition relay",
        "slide": "slide deck presentation slideshow",
        "warehouse": "warehouse inventory stockroom storage logistics",
    }.items()
    for synonym in alternatives.split()
}
SCHEMA = """
create table if not exists vault_index(
    identity text primary key, fingerprint text not null, terms text not null, vector text not null
)
"""


def tokens(text):
    return [
        word
        for word in re.findall(r"[^\W_]{2,}", text.casefold())
        if word not in STOP_WORDS
    ]


def vector(words):
    """Embed exact words, local concept synonyms, and spelling variation."""
    result = Counter()
    for word, count in Counter(words).items():
        weight = 1 + math.log(count)
        result[f"word:{word}"] += weight
        if word in CONCEPTS:
            result[f"concept:{CONCEPTS[word]}"] += weight * 0.85
        if len(word) >= 4:
            result.update(
                {f"gram:{word[i : i + 3]}": weight * 0.18 for i in range(len(word) - 2)}
            )
    norm = math.sqrt(sum(weight * weight for weight in result.values())) or 1
    return {feature: round(weight / norm, 6) for feature, weight in result.items()}


def link_key(path):
    return path.strip().removesuffix(".md").casefold()


def edges(rows):
    destinations = {}
    reverse = defaultdict(set)
    for row in rows:
        path = link_key(row.get("note_path", ""))
        if path and path not in destinations:
            destinations[path] = row["id"]
            reverse[path.rsplit("/", 1)[-1]].add(row["id"])
    result = defaultdict(set)
    for row in rows:
        for path in row.get("links", []):
            key = link_key(
                path.removeprefix("[[")
                .removesuffix("]]")
                .split("|", 1)[0]
                .split("#", 1)[0]
            )
            matches = reverse.get(key, set())
            neighbor = destinations.get(key) or (
                next(iter(matches)) if len(matches) == 1 else None
            )
            if neighbor and neighbor != row["id"]:
                result[row["id"]].add(neighbor)
                result[neighbor].add(row["id"])
    return result


def index_rows(db, rows):
    prior = {
        identity: (fingerprint, terms, embedding)
        for identity, fingerprint, terms, embedding in db.execute(
            "select identity,fingerprint,terms,vector from vault_index"
        )
    }
    for row in rows:
        text = " ".join(
            [
                row["title"],
                row["title"],
                row.get("source", ""),
                row.get("org", ""),
                row.get("person", ""),
                *row.get("aliases", ()),
                row["body"][:24000],
            ]
        )
        fingerprint = hashlib.sha256(text.encode()).hexdigest()
        cached = prior.get(row["id"])
        if cached and cached[0] == fingerprint:
            terms, embedding = json.loads(cached[1]), json.loads(cached[2])
        else:
            terms = dict(Counter(tokens(text)))
            embedding = vector(list(Counter(terms).elements()))
            db.execute(
                "insert or replace into vault_index values (?,?,?,?)",
                (row["id"], fingerprint, json.dumps(terms), json.dumps(embedding)),
            )
        yield row, terms, embedding


def search(db, rows, query, limit):
    query_words = tokens(query)
    wanted = set(query_words)
    if not wanted and query.strip():
        return []
    query_vector = vector(query_words)
    links = edges(rows)
    scores = {}
    document_frequency = Counter()
    indexed = list(index_rows(db, rows))
    for _, term_counts, _ in indexed:
        document_frequency.update(wanted & term_counts.keys())
    for row, term_counts, embedded in indexed:
        lexical = sum(
            (1 + math.log(min(term_counts[word], 3)))
            / math.sqrt(document_frequency[word])
            for word in wanted & term_counts.keys()
        ) / (math.sqrt(len(wanted)) or 1)
        similarity = sum(
            embedded.get(feature, 0) * value for feature, value in query_vector.items()
        )
        phrase = bool(query_words and " ".join(query_words) in row["title"].casefold())
        semantic = any(
            feature.startswith("concept:") and feature in embedded
            for feature in query_vector
        )
        if lexical or semantic or not wanted:
            authority = row.get("authority")
            confidence = {"human": 0.16, "provider": 0.10, "derived": 0.05}.get(
                authority, 0
            )
            direct = row["source"] in {"Gmail", "HubSpot", "Meeting transcripts"}
            weight = 0.84 if authority == "derived" else 1
            if row["folder"] == "sessions" and row.get("note_kind") != "decision":
                weight = 0.52
            elif row["folder"] == "outputs":
                weight = 0.65
            scores[row["id"]] = weight * (
                lexical + 1.35 * similarity + 0.25 * phrase + confidence + 0.15 * direct
            )

    # Follow a short path through the vault from the strongest matching references.
    anchors = sorted(scores, key=lambda identity: (-scores[identity], identity))[:3]
    for anchor in anchors:
        if not wanted:
            break
        neighboring = links[anchor] | {
            edge for near in links[anchor] for edge in links[near]
        }
        for neighbor in neighboring - {anchor}:
            scores[neighbor] = scores.get(neighbor, 0) + (
                0.09 if neighbor in links[anchor] else 0.03
            )
    eligible = [row for row in rows if row["id"] in scores]
    eligible.sort(key=lambda row: (-scores[row["id"]], row["id"]))
    return eligible[:limit]
