"""Change-set extraction, closure, replay and rollback on a real Relate store (no mocks)."""

from __future__ import annotations

import relate

from dryrun.changeset import Keyer, apply_a, canonical, closure_a, counts, diff, kind_counts, merge_keys, snapshot
from dryrun.ddmin import ddmin
from dryrun.pushgap import classify, summary

SEED = [
    "CREATE CONSTRAINT flag_id IF NOT EXISTS FOR (n:Flag) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT page_id IF NOT EXISTS FOR (n:Page) REQUIRE n.id IS UNIQUE",
    "CREATE (:Flag {id:'a', flag:'--x'}), (:Flag {id:'b', flag:'--x'}), (:Page {id:'p1'}), (:Page {id:'p2'})",
    "MATCH (p:Page {id:'p1'}), (f:Flag {id:'a'}) CREATE (p)-[:DOCUMENTS]->(f)",
    "MATCH (p:Page {id:'p2'}), (f:Flag {id:'b'}) CREATE (p)-[:DOCUMENTS]->(f)",
]
MOVE_AND_DELETE = """MATCH (old:Flag {id:'b'}) MATCH (new:Flag {id:'a'})
OPTIONAL MATCH (p:Page)-[d:DOCUMENTS]->(old) MERGE (p)-[:DOCUMENTS]->(new) DELETE d
WITH DISTINCT old DETACH DELETE old"""
QUESTION = "MATCH (p:Page)-[:DOCUMENTS]->(f:Flag) RETURN p.id, f.id ORDER BY p.id, f.id"


def store():
    conn = relate.connect(database=":memory:")
    for s in SEED:
        conn.execute(s)
    return conn


def rehearse(conn, write):
    conn.autocommit = False
    try:
        s0 = snapshot(conn)  # inside the tx, before the write
        conn.execute(write).fetchall()
        s1 = snapshot(conn)
    finally:
        conn.rollback()
        conn.autocommit = True
    return s0, s1


def test_diff_rollback_and_replay():
    conn = store()
    before = counts(conn)
    keyer = Keyer(merge_keys(conn))
    s0, s1 = rehearse(conn, MOVE_AND_DELETE)
    assert counts(conn) == before == (4, 2)
    ch = diff(s0, s1, keyer)
    assert kind_counts(ch) == {"RelCreate": 1, "RelDelete": 1, "NodeDelete": 1}
    assert {c.key for c in ch} == {
        'DOCUMENTS(Page{"id":"p2"})->(Flag{"id":"a"})',
        'DOCUMENTS(Page{"id":"p2"})->(Flag{"id":"b"})',
        'Flag{"id":"b"}',
    }
    # replay every change by element id on the pre-state reproduces the post-state
    conn.autocommit = False
    try:
        apply_a(conn, ch, range(len(ch)))
        assert canonical(snapshot(conn), keyer) == canonical(s1, keyer)
    finally:
        conn.rollback()
        conn.autocommit = True
    assert canonical(snapshot(conn), keyer) == canonical(s0, keyer)


def test_closure_pulls_relationship_deletes_of_a_deleted_node():
    conn = store()
    keyer = Keyer(merge_keys(conn))
    s0, s1 = rehearse(conn, MOVE_AND_DELETE)
    ch = diff(s0, s1, keyer)
    node_del = next(i for i, c in enumerate(ch) if c.kind == "NodeDelete")
    rel_del = next(i for i, c in enumerate(ch) if c.kind == "RelDelete")
    assert closure_a([node_del], ch) == sorted([node_del, rel_del])


def test_pushgap_and_ddmin():
    conn = store()
    keyer = Keyer(merge_keys(conn))
    pre = [list(r.values()) for r in conn.execute(QUESTION).fetchall()]
    s0, s1 = rehearse(conn, MOVE_AND_DELETE)
    ch = diff(s0, s1, keyer)
    v = classify(ch, s0, s1, keyer)
    assert summary(v) == "push cannot apply 2 of 3 changes"
    assert [x.carried for x in v] == [c.kind == "RelCreate" for c in ch]

    def flips(sub):
        conn.autocommit = False
        try:
            apply_a(conn, ch, sub)
            return [list(r.values()) for r in conn.execute(QUESTION).fetchall()] != pre
        finally:
            conn.rollback()
            conn.autocommit = True

    red = ddmin(len(ch), flips, lambda s: closure_a(s, ch))
    assert red.one_minimal
    assert len(red.kept) == 1  # either the new link or the removed one changes the answer on its own
    assert counts(conn) == (4, 2)


def test_parallel_relationship_is_not_carried():
    conn = store()
    keyer = Keyer(merge_keys(conn))
    s0, s1 = rehearse(conn, "MATCH (p:Page {id:'p1'}), (f:Flag {id:'a'}) CREATE (p)-[:DOCUMENTS]->(f)")
    ch = diff(s0, s1, keyer)
    (verdict,) = classify(ch, s0, s1, keyer)
    assert not verdict.carried and "parallel" in verdict.reason
