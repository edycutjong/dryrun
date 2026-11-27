"""Make the Neo4j/Relate seed from the published Relate docs graph.

Drops the statements that only carry `Section.embedding` vectors and the three search indexes (two FULLTEXT,
one VECTOR): Dry run never runs a model, and the 384-dimension vectors are most of the file's size.
Everything else (11 uniqueness constraints, every node and relationship) is kept byte for byte.

    python scripts/strip_seed.py data/docs-graph.cypher data/docs-graph.seed.cypher
"""

from __future__ import annotations

import hashlib
import re
import sys

SOURCE_SHA256 = "276b91a48c667aaa39700c2ecdfa5c44c409134592e90fc011668d91ed7f0574"
_EMBED = re.compile(r"SET s\.embedding = vector\(")
_INDEX = re.compile(r"^\s*CREATE (FULLTEXT|VECTOR) INDEX ")


def split_statements(text: str) -> list[str]:
    """Split the published script into statements: each ends with a line ending in `;`; leading comments skipped."""
    stmts: list[str] = []
    cur: list[str] = []
    for line in text.splitlines(keepends=True):
        if not cur and line.lstrip().startswith("//"):
            continue
        cur.append(line)
        if line.rstrip().endswith(";"):
            stmts.append("".join(cur).strip())
            cur = []
    if "".join(cur).strip():
        raise ValueError("trailing text after the last statement")
    return stmts


def keep(stmt: str) -> bool:
    return not (_EMBED.search(stmt) or _INDEX.match(stmt))


def strip(text: str) -> list[str]:
    return [s for s in split_statements(text) if keep(s)]


def main(argv: list[str]) -> int:
    src, dst = argv[1], argv[2]
    raw = open(src, "rb").read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != SOURCE_SHA256:
        print(f"source SHA-256 {digest} != expected {SOURCE_SHA256}", file=sys.stderr)
        return 1
    all_stmts = split_statements(raw.decode("utf-8"))
    kept = [s for s in all_stmts if keep(s)]
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write("// The Relate docs graph (https://relatedb.ai/docs/graph.cypher, SHA-256 " + SOURCE_SHA256 + "),\n")
        f.write("// minus the Section.embedding statements and the FULLTEXT/VECTOR indexes. Made by scripts/strip_seed.py.\n")
        for s in kept:
            f.write(s + "\n")
    print(f"{len(all_stmts)} statements in, {len(kept)} kept -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
