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
# A string literal or a backtick-quoted identifier: scanners skip both, so a `'` or `//` inside `a name` is not a string
# or a comment. Identifiers stay verbatim (labels and procedure names are read from them); only strings are blanked.
_TOK = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`(?:[^`]|``)*`")


def strip_comments(text: str) -> str:
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "'\"`":
            m = _TOK.match(text, i)
            j = m.end() if m else n
            out.append(text[i:j])
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")  # a separator: LOAD/**/CSV must stay two words for the guard
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def mask_strings(text: str) -> str:
    """Every string literal blanked to quotes + spaces of the same length, so scans never look inside a string and
    positions still line up with the original text."""
    return _TOK.sub(lambda m: m.group(0) if m.group(0)[0] == "`" else "'" + " " * (len(m.group(0)) - 2) + "'", text)


def split_statements(text: str) -> list[str]:
    """A `;`-separated list (outside strings and comments), empty statements dropped."""
    text = strip_comments(text)
    parts, cur, i, n = [], [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "'\"`":
            m = _TOK.match(text, i)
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
    ticks = [(m.start(), m.end()) for m in re.finditer(r"`(?:[^`]|``)*`", masked)]  # `$name` in an identifier is text
    out, last = [], 0
    for m in re.finditer(r"\$(\w+)", masked):
        if m.group(1) in params and not any(a <= m.start() < b for a, b in ticks):
            out.append(text[last:m.start()])
            out.append(literal(params[m.group(1)]))
            last = m.end()
    out.append(text[last:])
    return "".join(out)


# ---- DR2: the refuse list --------------------------------------------------------------------------------------------

_REFUSE_CLAUSES = [
    (r"\bLOAD\s+CSV\b", "LOAD CSV (needs a server-side CSV directory; cannot be rehearsed faithfully)"),
    (r"\bIN\s+(?:\$?\w+\s+)?(?:CONCURRENT\s+)?TRANSACTIONS\b",
     "CALL { … } IN TRANSACTIONS (not allowed in an explicit transaction)"),
    (r"\A\s*USE\b|\{\s*USE\b", "USE (the write must target the store being rehearsed)"),
    (r"\bCALL\s+(?:`[^`]*`|[A-Za-z_]\w*)(?:\s*\.\s*(?:`[^`]*`|[A-Za-z_]\w*))*\s*\(",
     "CALL <procedure> in a write (APOC and db.* procedures differ between engines)"),
    (r"\bCALL\s+(?:`[^`]*`|[A-Za-z_]\w*)\s*\.", "CALL <procedure> in a write (APOC and db.* procedures differ between engines)"),
    (r"\b(CREATE|DROP)\s+(OR\s+REPLACE\s+)?(INDEX|CONSTRAINT|RANGE\s+INDEX|TEXT\s+INDEX|POINT\s+INDEX|FULLTEXT\s+INDEX|"
     r"VECTOR\s+INDEX|LOOKUP\s+INDEX|DATABASE|ALIAS|USER|ROLE|GRAPH\s+TYPE)\b", "schema or admin statement"),
    # anchored to the statement start (a property named `show` or `alter` is not an admin command); EXPLAIN's
    # query_type 's' is the backstop for anything this misses
    (r"\A\s*SHOW\b", "SHOW (admin)"),
    (r"\A\s*(GRANT|REVOKE|DENY|ALTER|START\s+DATABASE|STOP\s+DATABASE)\b", "admin statement"),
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

_NODE = re.compile(r"\(\s*(?P<var>[A-Za-z_]\w*|`(?:[^`]|``)*`)?\s*(?P<labels>:[^{}()]*?)?\s*(?P<props>\{[^{}]*\})?\s*\)")
_NODE_START = re.compile(r"\(\s*(?:[A-Za-z_]\w*|`(?:[^`]|``)*`)?\s*(?::|\{|(?i:WHERE)\b)")
_TICKS = re.compile(r"`(?:[^`]|``)*`")
_CLAUSE = (r"MATCH|OPTIONAL|MERGE|CREATE|SET|DELETE|DETACH|REMOVE|UNWIND|CALL|RETURN|FOREACH|WITH|WHERE|ORDER|SKIP|LIMIT|"
           r"UNION|USE|LOAD")


def _var(nm: re.Match[str]) -> str | None:
    v = nm.group("var")
    return v[1:-1].replace("``", "`") if v and v.startswith("`") else v


def _barriers(masked: str) -> list[tuple[int, int, set[str] | None]]:
    """(start, end, kept names) where variables go out of scope. `;` and UNION drop every variable (None) to the end;
    `CALL (a, b) {` / `CALL { WITH a, b …` keep only the imported names, and only until the subquery's `}`; `WITH` keeps
    only the names it lists (an alias is a new name and carries no label) until the end of its subquery or statement.
    `STARTS WITH` / `ENDS WITH` are operators, not clauses."""
    t = _TICKS.sub(lambda m: "_" * len(m.group(0)), masked)
    inf = len(t) + 1
    out: list[tuple[int, int, set[str] | None]] = []
    calls: list[tuple[int, int]] = []
    for m in re.finditer(r"\bCALL\s*(\(([^()]*)\))?\s*\{", t, re.I):
        depth, j = 1, m.end()
        while j < len(t) and depth:
            depth += t[j] == "{"
            depth -= t[j] == "}"
            j += 1
        calls.append((m.start(), j))
        if m.group(2) is not None:
            keep: set[str] | None = set(re.findall(r"[A-Za-z_]\w*", m.group(2)))
        else:
            w = re.match(rf"\s*WITH\b(?P<items>.*?)(?=\b(?:{_CLAUSE})\b|$)", t[m.end():j], re.I | re.S)
            keep = _carried(w.group("items")) if w else set()
        out.append((m.start(), j, keep))
    for m in re.finditer(r";|\bUNION\b", t, re.I):
        out.append((m.start(), inf, None))
    for m in re.finditer(rf"\bWITH\b(?P<items>.*?)(?=\b(?:{_CLAUSE})\b|;|\}}|$)", t, re.I | re.S):
        if re.search(r"\b(STARTS|ENDS)\s+$", t[:m.start()], re.I):
            continue
        keep = _carried(m.group("items"))
        if keep is None:
            continue
        inside = [e for a, e in calls if a < m.start() < e]
        out.append((m.start(), min(inside) if inside else inf, keep))
    return sorted(out, key=lambda b: b[0])


def _carried(items_text: str) -> set[str] | None:
    """Names a WITH list carries as themselves; None for `WITH *` (everything carried)."""
    items, depth, cur = [], 0, ""
    for ch in re.sub(r"^\s*DISTINCT\b", "", items_text, flags=re.I):
        depth += ch in "([{"
        depth -= ch in ")]}"
        if ch == "," and depth == 0:
            items.append(cur)
            cur = ""
        else:
            cur += ch
    items.append(cur)
    if any(it.strip() == "*" for it in items):
        return None
    return {it.strip() for it in items if re.fullmatch(r"\s*[A-Za-z_]\w*\s*", it)}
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
    deleted_labels: set[str] = field(default_factory=set)
    unplaced: list[str] = field(default_factory=list)  # patterns no label places: the slice cannot be chosen for them
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"labels": sorted(self.labels), "types": sorted(self.types), "untyped": self.untyped,
                "unbounded": self.unbounded, "length": self.length, "anchors": [a.to_json() for a in self.anchors],
                "deletes": self.deletes, "deleted_labels": sorted(self.deleted_labels), "unplaced": self.unplaced,
                "notes": self.notes}


def _unquote(s: str) -> Any:
    if s[0] in "'\"":
        try:
            return json.loads('"' + s[1:-1].replace('"', '\\"').replace("\\'", "'") + '"')
        except ValueError:  # a raw newline or an escape JSON does not know: the literal text, never a crash
            return s[1:-1]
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


_PATTERN_KEYWORDS = {"MATCH", "MERGE", "CREATE", "DELETE", "WHERE", "EXISTS", "AND", "OR", "NOT", "XOR", "WITH", "SET",
                     "REMOVE", "RETURN", "UNWIND", "OPTIONAL", "DETACH", "IN", "ON"}


def _is_call(masked: str, start: int) -> bool:
    """True when the `(` at `start` opens a function call (`count(n)`), not a node pattern (`MATCH(n:L)` is a pattern)."""
    j = start
    while j > 0 and (masked[j - 1].isalnum() or masked[j - 1] == "_"):
        j -= 1
    word = masked[j:start]
    return bool(word) and word.upper() not in _PATTERN_KEYWORDS


def _longest_simple_path(edges: dict[str, list[tuple[str, int]]], cap: int = 22) -> int:
    """Largest hop total over simple paths of the (small) pattern graph: how far a write can reach from an anchor."""
    if len(edges) > cap:
        return sum(h for vs in edges.values() for _, h in vs) // 2
    best = 0

    def dfs(v: str, seen: set[str], total: int) -> None:
        nonlocal best
        best = max(best, total)
        for w, h in edges.get(v, []):
            if w not in seen:
                seen.add(w)
                dfs(w, seen, total + h)
                seen.discard(w)

    for v in edges:
        dfs(v, {v}, 0)
    return best


def footprint(write: str, params: dict[str, Any] | None, keys: dict[str, tuple[str, ...]]) -> Footprint:
    """Labels, types, anchors and pattern length of a write (one statement or a `;`-list).

    Pattern length is the sum of hops over each group of patterns that share a variable, across clauses, so a reach
    written as `MATCH (a)-[:T]->(b) MATCH (b)-[:U]->(c)` counts 2. A pattern chain in which no node carries a label (on
    itself or on its variable anywhere in the write), or a label expression with `!`/`%`, is reported in `unplaced`:
    the slice cannot be chosen for it, and coverage turns that into INCOMPLETE.
    """
    fp = Footprint()
    text = substitute(strip_comments(write), params)
    masked = mask_strings(text)
    fp.deletes = bool(re.search(r"\bDELETE\b", masked, re.I))
    nodes = [m for m in _NODE.finditer(masked) if not _is_call(masked, m.start())]
    # A `(var:` or `(:` the node regex could not read (an inline `WHERE f(x)`, a dynamic label `$(...)`) is a pattern
    # the slice is not chosen for: report it, so coverage says INCOMPLETE instead of rehearsing on a slice without it.
    spans = [(m.start(), m.end()) for m in nodes]
    for um in _NODE_START.finditer(masked):
        at = um.start()
        if not _is_call(masked, at) and not any(a <= at < b for a, b in spans):
            fp.unplaced.append(f"a node pattern Dry run cannot read: {' '.join(masked[at:at + 60].split())!r}")
    # A variable's label places its other occurrences only inside the same scope: the same statement, with no WITH,
    # UNION or CALL { between them that drops the variable. `MATCH (n:Term {id: 'x'}) …; MATCH (n) SET …` is two scopes.
    bars = _barriers(masked)

    def scoped(v: str | None, pos: int) -> str | None:
        if not v:
            return None
        return f"{v}@" + ",".join(str(at) for at, end, keep in bars if at < pos < end and (keep is None or v not in keep))

    sk = [scoped(_var(nm), nm.start()) for nm in nodes]
    var_labels: dict[str, set[str]] = {}
    node_labels: list[list[str]] = []
    anchors: dict[tuple[str, str], Anchor] = {}
    for idx, nm in enumerate(nodes):
        raw = re.split(r"\bWHERE\b", nm.group("labels") or "", maxsplit=1, flags=re.I)[0]  # inline `(n:L WHERE …)`
        if re.search(r"[!%]", re.sub(r"`(?:[^`]|``)*`", "", raw)):
            fp.unplaced.append(f"label expression {raw.strip()!r} cannot be placed")
        labels = [q.replace("``", "`") if q else w for q, w in re.findall(r"`((?:[^`]|``)*)`|([A-Za-z_]\w*)", raw)]
        node_labels.append(labels)
        if sk[idx]:
            var_labels.setdefault(sk[idx] or "", set()).update(labels)
        if not labels:
            continue
        fp.labels.update(labels)
        props = text[nm.start("props"):nm.end("props")] if nm.group("props") else ""
        lits = {k: _unquote(v) for k, v in _KEYVAL.findall(props)}
        for lb in labels:
            kp = keys.get(lb)
            if kp and all(p in lits for p in kp) and "|" not in raw:
                key = {p: lits[p] for p in kp}
                anchors.setdefault((lb, json.dumps(key, sort_keys=True)), Anchor(lb, key))
            else:
                anchors[(lb, "*")] = Anchor(lb, None)
    whole = {lb for (lb, k) in anchors if k == "*"}
    fp.anchors = sorted((a for (lb, k), a in anchors.items() if k == "*" or lb not in whole),
                        key=lambda a: (a.label, json.dumps(a.key, sort_keys=True)))
    # chains (consecutive node patterns joined by a relationship pattern) and variable-sharing groups
    parent = list(range(len(nodes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_of: dict[str, int] = {}
    for i in range(len(nodes)):
        v = sk[i]
        if v:
            if v in first_of:
                parent[find(i)] = find(first_of[v])
            else:
                first_of[v] = i
    hops_at: list[tuple[int, int]] = []
    chains: list[list[int]] = [[0]] if nodes else []
    for i in range(1, len(nodes)):
        rm = _REL.match(masked[nodes[i - 1].end():nodes[i].start()])
        if rm is None:
            chains.append([i])
            continue
        chains[-1].append(i)
        types, hops = _rel_hops(rm.group("body"))
        if types:
            fp.types.update(types)
        else:
            fp.untyped = True
        if hops is None:
            fp.unbounded = True
            hops = 0
        parent[find(i)] = find(i - 1)
        hops_at.append((i, hops))
    # pattern graph: one vertex per variable (anonymous nodes are their own vertex), one weighted edge per relationship
    vid = {i: (sk[i] or f"#{i}") for i in range(len(nodes))}
    edges: dict[str, list[tuple[str, int]]] = {}
    for i, h in hops_at:
        a_, b_ = vid[i - 1], vid[i]
        edges.setdefault(a_, []).append((b_, h))
        edges.setdefault(b_, []).append((a_, h))
    fp.length = _longest_simple_path(edges)

    def labelled(i: int) -> bool:
        v = sk[i]
        return bool(node_labels[i]) or bool(v and var_labels.get(v))

    placed_groups = {find(i) for i in range(len(nodes)) if labelled(i)}
    for ch in chains:
        if not any(find(i) in placed_groups for i in ch):
            seg = masked[nodes[ch[0]].start():nodes[ch[-1]].end()]
            fp.unplaced.append(f"no label places the pattern {seg.strip()[:80]!r}")
    if not nodes and looks_like_write(write):
        fp.unplaced.append("a write with no node pattern Dry run can read")
    for dm in re.finditer(r"\bDELETE\s*\(?\s*([A-Za-z_][\w \t,]*)", masked, re.I):
        for v in re.findall(r"[A-Za-z_]\w*", dm.group(1).split("\n")[0]):
            fp.deleted_labels |= var_labels.get(scoped(v, dm.start()) or "", set())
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
    types = "" if fp.untyped or not fp.types else ":" + "|".join(f"`{t}`" for t in sorted(fp.types))
    for a in fp.anchors:
        where = ""
        if a.key:
            where = " WHERE " + " AND ".join(f"a.`{k}` = {literal(v)}" for k, v in a.key.items())
            if fp.length > 0:
                out.append(f"MATCH p = (a:`{a.label}`)-[{types}*0..{fp.length}]-(){where} RETURN p")
            else:
                out.append(f"MATCH (a:`{a.label}`){where} RETURN a")
        else:
            # every node of the label: copy hop by hop (DISTINCT), never enumerate whole paths from every node
            out.append(f"MATCH (a:`{a.label}`) RETURN a")
            for k in range(1, fp.length + 1):
                if k == 1:
                    out.append(f"MATCH (a:`{a.label}`)-[r{types}]-(b) RETURN a, r, b")
                else:
                    out.append(f"MATCH (a:`{a.label}`)-[{types}*{k - 1}..{k - 1}]-(x)-[r{types}]-(b) RETURN DISTINCT x, r, b")
        if a.label in fp.deleted_labels:  # a deleted node loses every relationship: pull them all, one hop
            out.append(f"MATCH (a:`{a.label}`)-[r]-(b){where} RETURN a, r, b")
    return out
