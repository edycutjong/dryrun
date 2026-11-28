"""The verdict gate (W4): deterministic PASS / HOLD / INCOMPLETE / REFUSED, with the two axes printed apart.

I5: PASS ⇔ a classified write ∧ coverage complete ∧ a non-empty change set ∧ every changed pinned answer is expected ∧
the replay check passes ∧ the rollback restored the store ∧ the push gap is empty.
"""

from __future__ import annotations

from typing import Any

EXIT = {"PASS": 0, "HOLD": 3, "INCOMPLETE": 4, "REFUSED": 5, "UNCHECKED": 6}


def decide(R: dict[str, Any], coverage: dict[str, Any] | None) -> dict[str, Any]:
    """`coverage` None = not checked (replay without Neo4j): the best possible verdict is UNCHECKED, never PASS."""
    cl = R.get("classification", {})
    flipped = R.get("flipped", [])
    expect = set(R.get("expect", []))
    unasked = [q for q in flipped if q not in expect]
    n = len(R.get("changes", []))
    k = len(R.get("push_gap", []))
    answers = f"answers: {len(flipped)} changed ({len(unasked)} unasked)"
    if k:
        transport = f"transport: push cannot carry {k} of {n} changes"
    elif n == 0:
        transport = "transport: nothing to carry"
    else:
        transport = "transport: push can carry the 1 change" if n == 1 else f"transport: push can carry all {n} changes"
    reasons: list[str] = []
    axes: list[str] = []
    if cl.get("kind") == "REFUSED":
        return _out("REFUSED", ["refused before running: " + "; ".join(cl.get("refusals", []))], [], answers, transport,
                    unasked)
    if cl.get("kind") == "READ":
        return _out("REFUSED", ["a read, not a write: send it to the read path (relate serve --mcp read_cypher)"], [],
                    answers, transport, unasked)
    if cl.get("kind") == "UNSUPPORTED":
        return _out("HOLD", ["unsupported shape: " + cl.get("error", "")], ["classify"], answers, transport, unasked)
    if R.get("write_error"):
        return _out("HOLD", ["the write failed on the slice: " + R["write_error"]], ["write"], answers, transport, unasked)
    if coverage is not None and not coverage.get("complete", False):
        miss = coverage.get("misses", [])
        reasons.append(f"the slice does not hold everything the write or a pinned question reads ({len(miss)} miss"
                       f"{'es' if len(miss) != 1 else ''}: {', '.join(sorted({m['clause'] for m in miss}))})")
        return _out("INCOMPLETE", reasons, ["coverage"], answers, transport, unasked)
    if not R.get("rollback_restored", False) or not R.get("slice_unchanged", False):
        reasons.append("the store was not restored after rollback, or the pulled slice changed")
        axes.append("integrity")
    if n == 0:
        reasons.append("the write changed nothing on the slice: check its anchors")
        axes.append("answers")
    if not R.get("counter_check_ok", True):
        reasons.append("the change set disagrees with Relate's mutation counters")
        axes.append("integrity")
    if not R.get("replay_ok", True):
        reasons.append("change set not replayable")
        axes.append("integrity")
    if unasked:
        reasons.append(f"{len(unasked)} pinned answer(s) change that the request does not name: {', '.join(unasked)}")
        axes.append("answers")
    if k:
        reasons.append(f"push cannot carry {k} of {n} changes; pushed, Neo4j would end in a state the rehearsal never showed")
        axes.append("transport")
    if reasons:
        return _out("HOLD", reasons, axes, answers, transport, unasked)
    if coverage is None:
        return _out("UNCHECKED", ["passes on the slice; coverage against Neo4j not checked (no Neo4j here)"], [], answers,
                    transport, unasked)
    return _out("PASS", ["every changed answer was expected and push can carry every change"], [], answers, transport,
                unasked)


def _out(v: str, reasons: list[str], axes: list[str], answers: str, transport: str, unasked: list[str]) -> dict[str, Any]:
    return {"verdict": v, "reasons": reasons, "axes": sorted(set(axes)), "answers_line": answers,
            "transport_line": transport, "unasked": unasked, "exit": EXIT[v]}
