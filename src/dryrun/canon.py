"""Canonical answers: a pinned question's answer as a bag of rows, equal across Relate and Neo4j.

A node compares by its sorted labels and full property map (identity is not content); a relationship by its type and full
property map; scalars as returned; floats at 12 significant digits (the only tolerance). Rows are sorted, so an `ORDER BY`
tie never reads as a change.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def jdump(v: Any) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def value(v: Any) -> Any:
    """One returned value in engine-independent form (Relate `to_dict()` shapes and Neo4j Query API JSON shapes)."""
    if isinstance(v, float):
        return float(f"{v:.12g}")
    if isinstance(v, dict):
        if "labels" in v and "properties" in v:  # node, either engine
            return {"node": sorted(v["labels"]), "props": value(v["properties"])}
        if "type" in v and "properties" in v and ("startNodeElementId" in v or "start_node_element_id" in v):
            return {"rel": v["type"], "props": value(v["properties"])}
        if "nodes" in v and "relationships" in v:  # Relate path
            return {"path": [value(n) for n in v["nodes"]] + [value(r) for r in v["relationships"]]}
        return {k: value(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [value(x) for x in v]
    if hasattr(v, "to_dict"):
        return value(v.to_dict())
    return v


def bag(rows: list[list[Any]]) -> list[str]:
    """An answer: the sorted multiset of canonical rows."""
    return sorted(jdump([value(x) for x in r]) for r in rows)


def relate_rows(cur: Any) -> list[list[Any]]:
    return [list(r.to_dict().values()) for r in cur.fetchall()]
