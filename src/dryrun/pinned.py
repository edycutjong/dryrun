"""Pinned questions: read Cypher whose answers a team relies on, declared one per file in `pinned/<id>.cypher`.

File format: comment header lines `// pinned: <id>`, `// why: …`, `// scope: <stmt>; <stmt>` (optional, may repeat), then
one read statement. Checked at declaration: the guard passes, no write clause, `query_type` is "r" on the store, a
`LIMIT`/`SKIP` has an `ORDER BY`, the answer returns scalars or nodes (not relationships or paths), and every scope statement
names each label and relationship type the question names (so equal scope counts mean the slice holds what it reads).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dryrun import canon, cypher


class DeclarationError(ValueError):
    pass


@dataclass
class Question:
    id: str
    why: str
    text: str
    scope: list[str] = field(default_factory=list)
    path: str = ""

    @property
    def sha256(self) -> str:
        return canon.sha256_text(self.text)

    def names(self) -> tuple[set[str], set[str]]:
        """Labels and relationship types the question's token stream names."""
        t = cypher.mask_strings(cypher.strip_comments(self.text))
        labels = {m for m in re.findall(r"\(\s*\w*\s*:\s*`?(\w+)`?", t)}
        labels |= {m for m in re.findall(r"\bWHERE\s+\w+\s*:\s*`?(\w+)`?", t)}
        types = set()
        for body in re.findall(r"\[([^\]]*)\]", t):
            m = re.search(r":\s*([`\w|]+)", body)
            if m:
                types |= {x.strip("`") for x in m.group(1).split("|") if x.strip("`")}
        return labels, types

    def default_scope(self) -> list[str]:
        labels, types = self.names()
        return [f"MATCH (n:`{lb}`) RETURN n" for lb in sorted(labels)] + \
               [f"MATCH (a)-[r:`{t}`]->(b) RETURN a, r, b" for t in sorted(types)]

    def scopes(self) -> list[str]:
        return self.scope or self.default_scope()

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "why": self.why, "text": self.text, "scope": self.scope, "sha256": self.sha256}


def parse(path: Path) -> Question:
    qid, why = path.stem, ""
    scope: list[str] = []
    body: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("// pinned:"):
            qid = s.split(":", 1)[1].strip()
        elif s.startswith("// why:"):
            why = s.split(":", 1)[1].strip()
        elif s.startswith("// scope:"):
            scope += cypher.split_statements(s.split(":", 1)[1])
        elif s.startswith("//") and not body:
            continue
        else:
            body.append(line)
    text = "\n".join(body).strip().rstrip(";").strip()
    return Question(qid, why, text, scope, str(path))


def load(directory: str | Path) -> list[Question]:
    d = Path(directory)
    qs = [parse(p) for p in sorted(d.glob("*.cypher"))]
    ids = [q.id for q in qs]
    if len(ids) != len(set(ids)):
        raise DeclarationError(f"duplicate pinned question ids in {d}")
    return qs


def declare(q: Question, conn: Any | None = None) -> None:
    """Raise DeclarationError when the question breaks a declaration rule. `conn` (any Relate store) adds the
    query_type check."""
    refusals, _ = cypher.guard(q.text)
    if refusals:
        raise DeclarationError(f"{q.id}: {'; '.join(refusals)}")
    if len(cypher.split_statements(q.text)) != 1:
        raise DeclarationError(f"{q.id}: one statement per question")
    if cypher.looks_like_write(q.text):
        raise DeclarationError(f"{q.id}: a pinned question must be read-only")
    t = cypher.mask_strings(q.text)
    if re.search(r"\b(LIMIT|SKIP)\b", t, re.I) and not re.search(r"\bORDER\s+BY\b", t, re.I):
        raise DeclarationError(f"{q.id}: LIMIT/SKIP without ORDER BY can change without any write")
    labels, types = q.names()
    if q.scope:
        named_l, named_t = set(), set()
        for s in q.scope:
            sq = Question("scope", "", s)
            ll, tt = sq.names()
            named_l |= ll
            named_t |= tt
            if cypher.looks_like_write(s) or cypher.guard(s)[0]:
                raise DeclarationError(f"{q.id}: scope statement must be a plain read: {s}")
        missing = (labels - named_l) | (types - named_t)
        if missing:
            raise DeclarationError(f"{q.id}: scope does not name {sorted(missing)}")
    if conn is not None:
        summ = conn.execute("EXPLAIN " + q.text).consume()
        if summ.query_type != "r":
            raise DeclarationError(f"{q.id}: query_type is {summ.query_type!r}, not 'r'")


def ask_relate(conn: Any, qs: list[Question]) -> dict[str, list[str]]:
    out = {}
    for q in qs:
        rows = canon.relate_rows(conn.execute(q.text))
        _no_rels(q, rows)
        out[q.id] = canon.bag(rows)
    return out


def ask_neo4j(db: Any, qs: list[Question]) -> dict[str, list[str]]:
    out = {}
    for q in qs:
        rows = db.query(q.text).values
        _no_rels(q, rows)
        out[q.id] = canon.bag(rows)
    return out


def _no_rels(q: Question, rows: list[list[Any]]) -> None:
    for r in rows[:1]:
        for v in r:
            cv = canon.value(v)
            neo_path = isinstance(v, list) and len(v) > 1 and all(isinstance(x, dict) and "elementId" in x for x in v[:2]) \
                and "type" in v[1]
            if (isinstance(cv, dict) and ("rel" in cv or "path" in cv)) or neo_path:
                raise DeclarationError(f"{q.id}: return scalars or nodes, not relationships or paths")
