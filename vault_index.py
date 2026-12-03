"""Persisted offline keyword, embedding, and wikilink retrieval."""

import hashlib
import json
import math
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from sqlite3 import OperationalError
from threading import Lock
from urllib import request

from local_writer import installed_local_model, local_json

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
DENSE_SCHEMA = """
create table if not exists vault_dense(
    identity text not null, position integer not null, fingerprint text not null,
    model text not null, embedding text not null, primary key(identity, position)
)
"""
FTS_SCHEMA = "create virtual table if not exists vault_fts using fts5(identity UNINDEXED, title, body)"
EMBED_MODEL = "all-minilm:22m"
EMBED_REVISION = "fieldwork-minilm-chunks-v1"
MAX_DENSE_CHUNKS_PER_PASS = 96
DENSE_INPUT_LIMIT = 1050
DENSE_OVERLAP = 150


def prepare_full_text(db):
    db.execute(DENSE_SCHEMA)
    try:
        columns = {column[1] for column in db.execute("pragma table_info(vault_fts)")}
        if columns and "identity" not in columns:
            db.execute("drop table vault_fts")
        db.execute(FTS_SCHEMA)
    except OperationalError as exc:
        if "no such module: fts5" not in str(exc):
            raise


def fts_available(db):
    return bool(
        db.execute("select 1 from sqlite_master where name='vault_fts'").fetchone()
    )


def remove_index(db, identity):
    if fts_available(db):
        db.execute("delete from vault_fts where identity=?", (identity,))
    db.execute("delete from vault_index where identity=?", (identity,))
    db.execute("delete from vault_dense where identity=?", (identity,))


class LocalEmbeddings:
    """Use only an installed GGUF embedding model on the fixed loopback server."""

    def __init__(self, model=EMBED_MODEL):
        self.model = model
        self._lock = Lock()
        self._next_check = 0
        self._revision = None
        self._queries = {}

    def revision(self):
        check_time = time.monotonic()
        with self._lock:
            if check_time < self._next_check:
                return self._revision
        try:
            response = local_json("http://127.0.0.1:11434/api/tags", check_time + 1.5)
            model = next(
                item
                for item in response["models"]
                if installed_local_model(item)
                and item.get("name") == self.model
                and item.get("digest")
            )
            revision = f"{self.model}/{model['digest']}/{EMBED_REVISION}"
        except (OSError, KeyError, StopIteration, TypeError, ValueError):
            revision = None
        with self._lock:
            if check_time + 15 >= self._next_check:
                self._next_check = check_time + 15
                self._revision = revision
            return self._revision

    def embed(self, texts):
        req = request.Request(
            "http://127.0.0.1:11434/api/embed",
            data=json.dumps(
                {"model": self.model, "input": texts, "keep_alive": "2m"}
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            result = local_json(req, time.monotonic() + 12)
            vectors = result.get("embeddings") if isinstance(result, dict) else None
            if (
                not isinstance(vectors, list)
                or result.get("model") != self.model
                or len(vectors) != len(texts)
                or not all(
                    isinstance(values, list)
                    and values
                    and all(
                        type(value) in (int, float) and math.isfinite(value)
                        for value in values
                    )
                    for values in vectors
                )
                or len({len(values) for values in vectors}) != 1
            ):
                return []
            return [unit(values) for values in vectors]
        except (OSError, ValueError):
            return []

    def query(self, text, revision):
        key = (text, revision)
        with self._lock:
            cached = self._queries.get(key)
        if cached is not None:
            return cached
        answer = self.embed([text[:4000]])
        if not answer:
            return []
        with self._lock:
            if len(self._queries) >= 32 and key not in self._queries:
                self._queries.pop(next(iter(self._queries)))
            return self._queries.setdefault(key, answer[0])


def unit(values):
    norm = math.sqrt(sum(value * value for value in values)) or 1
    return [round(value / norm, 7) for value in values]


def text_chunks(row):
    title = row["title"][:220]
    body = row["body"].strip()
    if not body:
        yield title
        return
    step = DENSE_INPUT_LIMIT - DENSE_OVERLAP
    for start in range(0, len(body), step):
        stop = start + DENSE_INPUT_LIMIT
        yield title + "\n" + body[start:stop]
        if stop >= len(body):
            break


def update_dense(rows, embeddings, revision, snapshot):
    cached = {
        (identity, position): (fingerprint, embedding)
        for identity, position, fingerprint, model, embedding in snapshot
        if model == revision
    }
    positions = defaultdict(set)
    for identity, position in cached:
        positions[identity].add(position)
    queue = []
    matches = defaultdict(list)
    obsolete = []
    for row in rows:
        identity = row["id"]
        pending = []
        for position, text in enumerate(text_chunks(row)):
            fingerprint = hashlib.sha256(text.encode()).hexdigest()
            previous = cached.get((identity, position))
            if previous and previous[0] == fingerprint:
                matches[identity].append(json.loads(previous[1]))
            elif len(pending) < MAX_DENSE_CHUNKS_PER_PASS:
                pending.append((identity, position, fingerprint, text))
        if pending:
            queue.append(iter(pending))
        if any(prior > position for prior in positions[identity]):
            obsolete.append((identity, position))
    if not queue:
        return matches, (), obsolete
    # Give each note a first pass before spending the batch on a long document.
    pending = []
    while queue and len(pending) < MAX_DENSE_CHUNKS_PER_PASS:
        remaining = []
        for chunks in queue:
            chunk = next(chunks, None)
            if chunk is not None:
                pending.append(chunk)
                remaining.append(chunks)
            if len(pending) == MAX_DENSE_CHUNKS_PER_PASS:
                break
        queue = remaining
    vectors = embeddings.embed([entry[3] for entry in pending])
    entries = []
    for (identity, position, fingerprint, _), vector in zip(pending, vectors):
        entries.append(
            (
                identity,
                position,
                fingerprint,
                revision,
                json.dumps(vector, separators=(",", ":")),
            ),
        )
        matches[identity].append(vector)
    return matches, entries, obsolete


def dense_scores(rows, query, embeddings, snapshot):
    if not embeddings or not query.strip() or not rows:
        return {}, ((), ())
    revision = embeddings.revision()
    if not revision:
        return {}, ((), ())
    query_vector = embeddings.query(query, revision)
    if not query_vector:
        return {}, ((), ())
    candidates, entries, obsolete = update_dense(rows, embeddings, revision, snapshot)
    scores = {
        identity: max(
            sum(left * right for left, right in zip(query_vector, chunk))
            for chunk in chunks
            if len(chunk) == len(query_vector)
        )
        for identity, chunks in candidates.items()
        if any(len(chunk) == len(query_vector) for chunk in chunks)
    }
    return scores, (entries, obsolete)


def apply_dense_updates(db, updates):
    entries, obsolete = updates
    if obsolete:
        db.executemany(
            "delete from vault_dense where identity=? and position>?", obsolete
        )
    if entries:
        db.executemany("insert or replace into vault_dense values (?,?,?,?,?)", entries)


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
    full_text = fts_available(db)
    indexed = (
        {row[0] for row in db.execute("select identity from vault_fts")}
        if full_text
        else set()
    )
    for row in rows:
        header = " ".join(
            [
                row["title"],
                row["title"],
                row.get("source", ""),
                row.get("org", ""),
                row.get("person", ""),
                *row.get("aliases", ()),
            ]
        )
        text = header + "\n" + row["body"]
        fingerprint = hashlib.sha256(text.encode()).hexdigest()
        cached = prior.get(row["id"])
        if cached and cached[0] == fingerprint:
            _, raw_terms, raw_embedding = cached
            terms, embedding = json.loads(raw_terms), json.loads(raw_embedding)
        else:
            terms = dict(Counter(tokens(text[:24000])))
            embedding = vector(list(Counter(terms).elements()))
            db.execute(
                """insert into vault_index values (?,?,?,?)
                on conflict(identity) do update set fingerprint=excluded.fingerprint,
                terms=excluded.terms, vector=excluded.vector""",
                (row["id"], fingerprint, json.dumps(terms), json.dumps(embedding)),
            )
        if full_text and (
            not cached or cached[0] != fingerprint or row["id"] not in indexed
        ):
            db.execute("delete from vault_fts where identity=?", (row["id"],))
            db.execute(
                "insert into vault_fts(identity,title,body) values (?,?,?)",
                (row["id"], row["title"], text),
            )
        yield row, terms, embedding


def full_text_scores(db, wanted):
    if not wanted or not fts_available(db):
        return {}
    expression = " OR ".join(f'"{word}"' for word in sorted(wanted)[:64])
    return dict(
        db.execute(
            "select identity, -bm25(vault_fts, 0.0, 1.7, 1.0) from vault_fts "
            "where vault_fts match ?",
            (expression,),
        )
    )


@dataclass(frozen=True)
class PreparedSearch:
    rows: list
    query: str
    limit: int
    query_words: list
    indexed: list
    full_text: dict
    dense_snapshot: list


def prepare_search(db, rows, query, limit, embeddings):
    words = tokens(query)
    if not words and query.strip():
        return PreparedSearch([], query, limit, [], [], {}, [])
    indexed = list(index_rows(db, rows))
    full_text = full_text_scores(db, set(words))
    snapshot = []
    if embeddings and words:
        identities = [row["id"] for row in rows]
        for offset in range(0, len(identities), 512):
            batch = identities[offset : offset + 512]
            placeholders = ",".join("?" for _ in batch)
            snapshot.extend(
                db.execute(
                    "select identity,position,fingerprint,model,embedding from vault_dense "
                    f"where identity in ({placeholders})",
                    batch,
                )
            )
    return PreparedSearch(rows, query, limit, words, indexed, full_text, snapshot)


def rank_search(prepared, embeddings):
    rows, indexed, full_text = prepared.rows, prepared.indexed, prepared.full_text
    query_words = prepared.query_words
    wanted = set(query_words)
    query_vector = vector(query_words)
    links = edges(rows)
    scores = {}
    document_frequency = Counter()
    dense, updates = dense_scores(
        sorted(
            rows,
            key=lambda row: (
                -full_text.get(row["id"], 0),
                row["authority"] != "derived",
                row["id"],
            ),
        ),
        prepared.query,
        embeddings,
        prepared.dense_snapshot,
    )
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
        meaning = dense.get(row["id"], 0)
        # MiniLM identifies additional candidates above a conservative cosine floor.
        full_text_rank = full_text.get(row["id"], 0)
        if lexical or full_text_rank or semantic or meaning >= 0.47 or not wanted:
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
                lexical
                + 1.35 * similarity
                + 0.25 * phrase
                + confidence
                + 0.15 * row.get("relevance", direct)
                + min(0.35, full_text_rank * 0.025)
                + max(0, meaning - 0.30) * 1.7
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
    return eligible[: prepared.limit], updates


def search(db, rows, query, limit, embeddings=None):
    prepared = prepare_search(db, rows, query, limit, embeddings)
    ranked, updates = rank_search(prepared, embeddings)
    apply_dense_updates(db, updates)
    return ranked
