"""Cypher text, read without a parser: statements, the DR2 guard (refuse list), and a write's footprint.

The guard and the footprint work on a token stream with comments removed and string literals masked, so a word inside a
string never triggers a rule. Parameters are substituted as literals before the footprint is read, so `{id: $old}` counts
as a key literal (architecture §3). Anything the footprint cannot place is reported, never guessed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

_STR = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")


def strip_comments(text: str) -> str:
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "'\"":
            m = _STR.match(text, i)
            j = m.end() if m else n
            out.append(text[i:j])
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def mask_strings(text: str) -> str:
    """Every string literal blanked to quotes + spaces of the same length, so scans never look inside a string and
    positions still line up with the original text."""
    return _STR.sub(lambda m: "'" + " " * (len(m.group(0)) - 2) + "'", text)


def split_statements(text: str) -> list[str]:
    """A `;`-separated list (outside strings and comments), empty statements dropped."""
    text = strip_comments(text)
    parts, cur, i, n = [], [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "'\"":
            m = _STR.match(text, i)
            j = m.end() if m else n
            cur.append(text[i:j])
            i = j
            continue
        if ch == ";":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def literal(v: Any) -> str:
    """A Python value as a Cypher literal."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(literal(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"`{k}`: {literal(x)}" for k, x in v.items()) + "}"
    return literal(json.dumps(v, default=str))


def substitute(text: str, params: dict[str, Any] | None) -> str:
    if not params:
        return text
    masked = mask_strings(text)
    out, last = [], 0
    for m in re.finditer(r"\$(\w+)", masked):
        if m.group(1) in params:
            out.append(text[last:m.start()])
            out.append(literal(params[m.group(1)]))
            last = m.end()
    out.append(text[last:])
    return "".join(out)


# ---- DR2: the refuse list --------------------------------------------------------------------------------------------

_REFUSE_CLAUSES = [
    (r"\bLOAD\s+CSV\b", "LOAD CSV (needs a server-side CSV directory; cannot be rehearsed faithfully)"),
    (r"\bIN\s+(CONCURRENT\s+)?TRANSACTIONS\b", "CALL { … } IN TRANSACTIONS (not allowed in an explicit transaction)"),
    (r"^\s*USE\b|\bUSE\s+\w", "USE (the write must target the store being rehearsed)"),
    (r"\bCALL\s+[A-Za-z_][\w.]*\s*\(", "CALL <procedure> in a write (APOC and db.* procedures differ between engines)"),
    (r"\bCALL\s+[A-Za-z_]\w*\.[\w.]+", "CALL <procedure> in a write (APOC and db.* procedures differ between engines)"),
    (r"\b(CREATE|DROP)\s+(OR\s+REPLACE\s+)?(INDEX|CONSTRAINT|RANGE\s+INDEX|TEXT\s+INDEX|POINT\s+INDEX|FULLTEXT\s+INDEX|"
     r"VECTOR\s+INDEX|LOOKUP\s+INDEX|DATABASE|ALIAS|USER|ROLE|GRAPH\s+TYPE)\b", "schema or admin statement"),
    (r"\bSHOW\b", "SHOW (admin)"),
    (r"\b(GRANT|REVOKE|DENY|ALTER|START\s+DATABASE|STOP\s+DATABASE)\b", "admin statement"),
]
_REFUSE_FUNCS = [
    (r"\brand\s*\(", "rand() is non-deterministic"),
    (r"\b(uuid|randomUUID)\s*\(\s*\)", "uuid() / randomUUID() without arguments is non-deterministic"),
    (r"\btimestamp\s*\(", "timestamp() reads the clock"),
    (r"\b(date|time|localtime|datetime|localdatetime|local_time|local_datetime|zoned_time|zoned_datetime)\s*\(\s*\)",
     "a temporal constructor without an argument reads the clock"),
    (r"\.(realtime|statement|transaction)\s*\(", "a clock variant (.realtime/.statement/.transaction) reads the clock"),
]
_WRITE_WORDS = re.compile(r"\b(CREATE|MERGE|SET|DELETE|REMOVE|DETACH|FOREACH)\b", re.I)


def guard(statement: str) -> tuple[list[str], list[str]]:
    """(refusals, warnings) for one statement. A refusal means it is never rehearsed or run."""
    t = mask_strings(strip_comments(statement))
    refusals = [why for pat, why in _REFUSE_CLAUSES if re.search(pat, t, re.I | re.M)]
    refusals += [why for pat, why in _REFUSE_FUNCS if re.search(pat, t, re.I)]
    warnings = []
    if re.search(r"\b(collect\s*\(|SKIP\b|LIMIT\b)", t, re.I) and not re.search(r"\bORDER\s+BY\b", t, re.I):
        warnings.append("order-dependent: collect()/SKIP/LIMIT without ORDER BY")
    return sorted(set(refusals)), warnings


def looks_like_write(statement: str) -> bool:
    return bool(_WRITE_WORDS.search(mask_strings(strip_comments(statement))))


# ---- the write's footprint (architecture §3, part 2) ----------------------------------------------------------------

_NODE = re.compile(r"\(\s*(?P<var>[A-Za-z_]\w*)?\s*(?P<labels>(?::\s*`?[A-Za-z_][\w]*`?\s*)*)(?P<props>\{[^{}]*\})?\s*\)")
_REL = re.compile(r"^\s*<?-\s*(?:\[(?P<body>[^\]]*)\])?\s*->?\s*$")
_KEYVAL = re.compile(r"`?(\w+)`?\s*:\s*('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|-?\d+(?:\.\d+)?|true|false)")


@dataclass
class Anchor:
    label: str
    key: dict[str, Any] | None  # literal merge-key map, or None = every node of the label

    def to_json(self) -> dict[str, Any]:
        return {"label": self.label, "key": self.key}


@dataclass
class Footprint:
    labels: set[str] = field(default_factory=set)
    types: set[str] = field(default_factory=set)
    untyped: bool = False  # an untyped relationship pattern: every type counts
    unbounded: bool = False  # a variable-length pattern without an upper bound
    length: int = 0  # the longest chained pattern, in hops
    anchors: list[Anchor] = field(default_factory=list)
    deletes: bool = False  # DELETE / DETACH DELETE: every type counts for the deleted nodes
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"labels": sorted(self.labels), "types": sorted(self.types), "untyped": self.untyped,
                "unbounded": self.unbounded, "length": self.length, "anchors": [a.to_json() for a in self.anchors],
                "deletes": self.deletes, "notes": self.notes}


def _unquote(s: str) -> Any:
    if s[0] in "'\"":
        return json.loads('"' + s[1:-1].replace('"', '\\"').replace("\\'", "'") + '"')
    if s in ("true", "false"):
        return s == "true"
    return float(s) if "." in s else int(s)


def _rel_hops(body: str | None) -> tuple[list[str], int | None]:
    """Types named and the hop count of one relationship pattern; hops None = unbounded."""
    body = body or ""
    m = re.search(r":\s*([`\w|:\s]+?)\s*(?:\*|\{|$)", body)
    types = [t.strip(" `:") for t in re.split(r"\|", m.group(1))] if m else []
    types = [t for t in types if t]
    star = re.search(r"\*\s*(\d*)\s*(\.\.\s*(\d*))?", body)
    if not star:
        return types, 1
    lo, rng, hi = star.group(1), star.group(2), star.group(3)
    if rng is None:
        return types, int(lo) if lo else None
    return types, int(hi) if hi else None


def footprint(write: str, params: dict[str, Any] | None, keys: dict[str, tuple[str, ...]]) -> Footprint:
    """Labels, types, anchors and pattern length of a write (one statement or a `;`-list)."""
    fp = Footprint()
    text = substitute(strip_comments(write), params)
    masked = mask_strings(text)
    fp.deletes = bool(re.search(r"\bDELETE\b", masked, re.I))
    nodes = list(_NODE.finditer(masked))
    anchors: dict[tuple[str, str], Anchor] = {}
    for nm in nodes:
        labels = [lb.strip(" `") for lb in re.findall(r":\s*`?([A-Za-z_]\w*)`?", nm.group("labels") or "")]
        if not labels:
            continue
        fp.labels.update(labels)
        props = text[nm.start("props"):nm.end("props")] if nm.group("props") else ""
        lits = {k: _unquote(v) for k, v in _KEYVAL.findall(props)}
        for lb in labels:
            kp = keys.get(lb)
            if kp and all(p in lits for p in kp):
                key = {p: lits[p] for p in kp}
                anchors.setdefault((lb, json.dumps(key, sort_keys=True)), Anchor(lb, key))
            else:
                anchors[(lb, "*")] = Anchor(lb, None)
    # a label bound without a key literal anchors every node of it, which subsumes its keyed anchors
    whole = {lb for (lb, k) in anchors if k == "*"}
    fp.anchors = sorted((a for (lb, k), a in anchors.items() if k == "*" or lb not in whole),
                        key=lambda a: (a.label, json.dumps(a.key, sort_keys=True)))
    # relationship patterns and chain length: consecutive node patterns joined by a relationship pattern
    chain = 0
    best = 0
    for prev, cur in zip(nodes, nodes[1:], strict=False):
        between = masked[prev.end():cur.start()]
        rm = _REL.match(between)
        if rm is None:
            chain = 0
            continue
        types, hops = _rel_hops(rm.group("body"))
        if types:
            fp.types.update(types)
        else:
            fp.untyped = True
        if hops is None:
            fp.unbounded = True
            hops = 0
        chain += hops
        best = max(best, chain)
    # a relationship pattern written with an anonymous end, e.g. (a)-[:T]->() is covered above; bare `--` too
    fp.length = best
    if fp.unbounded:
        fp.notes.append("unbounded variable-length pattern: whole-label scope for every label it can reach")
    return fp


def pull_statements(fp: Footprint) -> list[str]:
    """The write-footprint part of the slice: paths of length 0..r from every anchor over the types the write names."""
    out = []
    if fp.unbounded:
        for lb in sorted(fp.labels):
            out.append(f"MATCH (n:`{lb}`) RETURN n")
        for t in sorted(fp.types):
            out.append(f"MATCH (a)-[r:`{t}`]->(b) RETURN a, r, b")
        if fp.untyped:
            out.append("MATCH (a)-[r]->(b) RETURN a, r, b")
        return out
    rel = ""
    if fp.length > 0:
        types = "" if fp.untyped or not fp.types else ":" + "|".join(f"`{t}`" for t in sorted(fp.types))
        rel = f"-[{types}*0..{fp.length}]-()"
    for a in fp.anchors:
        where = ""
        if a.key:
            where = " WHERE " + " AND ".join(f"a.`{k}` = {literal(v)}" for k, v in a.key.items())
        if rel:
            out.append(f"MATCH p = (a:`{a.label}`){rel}{where} RETURN p")
        else:
            out.append(f"MATCH (a:`{a.label}`){where} RETURN a")
    return out
