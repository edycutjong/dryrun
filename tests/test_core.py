"""Core flow on real Relate stores (no mocks of Relate): classify, rehearse, change set, push gap, ddmin, verdict, record."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import relate

from dryrun import canon, cypher, pinned, push, rehearse, verdict
from dryrun.pinned import DeclarationError, Question

ROOT = Path(__file__).resolve().parents[1]

QS = [
    Question("people-in-acme", "", "MATCH (p:Person)-[:WORKS_AT]->(:Company {id: 'acme'}) RETURN p.id AS id, p.role AS role"),
    Question("companies", "", "MATCH (c:Company) RETURN c.id AS id"),
]


@pytest.fixture()
def store(tmp_path: Path) -> Path:
    p = tmp_path / "slice.rl"
    c = relate.connect(database=str(p))
    c.execute("CREATE CONSTRAINT person_id FOR (n:Person) REQUIRE n.id IS UNIQUE")
    c.execute("CREATE CONSTRAINT company_id FOR (n:Company) REQUIRE n.id IS UNIQUE")
    c.execute("CREATE (a:Person {id: 'ada', role: 'eng'}), (g:Person {id: 'grace', role: 'eng'}), "
              "(acme:Company {id: 'acme'}), (init:Company {id: 'initech'}), "
              "(a)-[:WORKS_AT]->(acme), (g)-[:WORKS_AT]->(acme)")
    c.close()
    return p


def reh(store: Path, tmp_path: Path, write: str, expect: list[str] | None = None, params: dict | None = None) -> dict:
    return rehearse.rehearse(store, write, params or {}, QS, expect or [], tmp_path / "work")


def test_split_and_guard():
    assert cypher.split_statements("CREATE (:A {t: 'a;b'}); // c;\nCREATE (:B)") == ["CREATE (:A {t: 'a;b'})", "CREATE (:B)"]
    bad = {
        "MATCH (n) SET n.r = rand()": "rand",
        "LOAD CSV FROM 'x' AS row CREATE (:A)": "LOAD CSV",
        "CALL apoc.create.addLabels(n, ['X'])": "procedure",
        "CALL { CREATE (:A) } IN TRANSACTIONS": "TRANSACTIONS",
        "CREATE INDEX i FOR (n:A) ON (n.x)": "schema",
        "MATCH (n) SET n.at = datetime()": "clock",
        "MATCH (n) SET n.u = randomUUID()": "uuid",
    }
    for stmt, word in bad.items():
        refusals, _ = cypher.guard(stmt)
        assert refusals and any(word.lower() in r.lower() for r in refusals), stmt
    for ok in ("MATCH (n) SET n.at = datetime('2026-11-28')", "UNWIND $r AS x FOREACH (_ IN [1] | CREATE (:A {v: x}))",
               "MATCH (n) WHERE n.t = 'rand() LOAD CSV' SET n.x = 1"):
        assert cypher.guard(ok)[0] == [], ok


def test_footprint_anchors_length_and_params():
    keys = {"Flag": ("id",), "Page": ("id",)}
    fp = cypher.footprint("MATCH (f:Flag {id: $old})<-[:DOCUMENTS]-(p:Page) SET f.x = 1", {"old": "push-query"}, keys)
    assert {(a.label, json.dumps(a.key)) for a in fp.anchors} == {("Flag", '{"id": "push-query"}'), ("Page", "null")}
    assert fp.length == 1 and fp.types == {"DOCUMENTS"} and not fp.untyped
    fp2 = cypher.footprint("MATCH (a:Page {id: 'x'})-[*1..3]->(b) DETACH DELETE b", {}, keys)
    assert fp2.untyped and fp2.length == 3 and fp2.deletes
    fp3 = cypher.footprint("MATCH (a:Page)-[:LINKS_TO*]->(b:Page) SET b.y = 1", {}, keys)
    assert fp3.unbounded
    stmts = cypher.pull_statements(fp)
    assert any("`Flag`" in s and "push-query" in s and "*0..1" in s for s in stmts)


def test_committed_pinned_questions_declare(store: Path):
    qs = pinned.load(ROOT / "pinned")
    assert len(qs) == 9
    c = relate.connect(database=str(store), read_only=True)
    try:
        for q in qs:
            pinned.declare(q, c)
    finally:
        c.close()


@pytest.mark.parametrize("text,scope,msg", [
    ("MATCH (n:Person) RETURN n.id LIMIT 1", [], "LIMIT"),
    ("MATCH (n:Person) SET n.x = 1 RETURN n", [], "read-only"),
    ("MATCH (n:Person)-[:WORKS_AT]->(c:Company) RETURN n.id", ["MATCH (n:Person) RETURN n"], "scope does not name"),
])
def test_declaration_rules(text: str, scope: list[str], msg: str):
    with pytest.raises(DeclarationError, match=msg):
        pinned.declare(Question("q", "", text, scope))


def test_canon_float_tolerance_and_node_shapes():
    assert canon.bag([[0.1 + 0.2]]) == canon.bag([[0.3]])
    relate_node = {"id": 0, "element_id": "4:x:n0", "labels": ["B", "A"], "properties": {"id": 1}}
    neo_node = {"elementId": "4:abc:9", "labels": ["A", "B"], "properties": {"id": 1}}
    assert canon.bag([[relate_node]]) == canon.bag([[neo_node]])


def test_nonkey_set_on_returned_node_flips_and_rolls_back(store: Path, tmp_path: Path):
    """Eval case 12: a SET of a non-key property on a node a pinned question returns flips that question."""
    sha = canon.sha256_file(store)
    R = reh(store, tmp_path, "MATCH (p:Person {id: 'ada'}) SET p.role = 'manager'")
    assert R["flipped"] == ["people-in-acme"]
    assert R["rollback_restored"] and R["slice_unchanged"] and canon.sha256_file(store) == sha  # I1, I2
    assert R["replay_ok"] and R["counter_check_ok"]  # I3
    assert [c["kind"] for c in R["changes"]] == ["PropSet"] and R["push_gap"] == []
    V = verdict.decide(R, {"complete": True})
    assert V["verdict"] == "HOLD" and V["axes"] == ["answers"]
    V2 = verdict.decide(reh(store, tmp_path, "MATCH (p:Person {id: 'ada'}) SET p.role = 'manager'",
                            expect=["people-in-acme"]), {"complete": True})
    assert V2["verdict"] == "PASS" and V2["exit"] == 0


def test_delete_is_a_push_gap_and_ddmin_is_one_minimal(store: Path, tmp_path: Path):
    w = "MATCH (p:Person {id: 'grace'}) DETACH DELETE p"
    R = reh(store, tmp_path, w, expect=["people-in-acme"])
    kinds = sorted(c["kind"] for c in R["changes"])
    assert kinds == ["NodeDelete", "RelDelete"]
    assert len(R["push_gap"]) == 2 and all(not c["pushable"] for c in R["changes"])
    V = verdict.decide(R, {"complete": True})
    assert V["verdict"] == "HOLD" and "transport" in V["axes"] and "push cannot carry 2 of 2" in V["transport_line"]
    red = R["reductions"]["people-in-acme"]
    assert red["one_minimal"] and len(red["kept"]) == 1
    R2 = reh(store, tmp_path, w, expect=["people-in-acme"])
    assert R2["reductions"]["people-in-acme"]["kept"] == red["kept"]  # deterministic


def test_keychange_and_unkeyed_create_are_gaps(store: Path, tmp_path: Path):
    R = reh(store, tmp_path, "MATCH (c:Company {id: 'initech'}) SET c.id = 'initrode' CREATE (:Note {t: 'x'})")
    reasons = {c["kind"]: c["pushable"] for c in R["changes"]}
    assert reasons == {"KeyChange": False, "NodeCreate": False}
    assert verdict.decide(R, {"complete": True})["verdict"] == "HOLD"


def test_empty_refused_read_unsupported(store: Path, tmp_path: Path):
    assert verdict.decide(reh(store, tmp_path, "MATCH (p:Person {id: 'nobody'}) SET p.x = 1"),
                          {"complete": True})["reasons"][0].startswith("the write changed nothing")
    assert verdict.decide(reh(store, tmp_path, "MATCH (n) SET n.r = rand()"), {"complete": True})["verdict"] == "REFUSED"
    rd = verdict.decide(reh(store, tmp_path, "MATCH (n:Person) RETURN n.id"), {"complete": True})
    assert rd["verdict"] == "REFUSED" and "read path" in rd["reasons"][0]
    assert verdict.decide(reh(store, tmp_path, "MATCH (n:Person) SET n.x = "), {"complete": True})["verdict"] == "HOLD"


def test_verdict_incomplete_and_unchecked(store: Path, tmp_path: Path):
    R = reh(store, tmp_path, "MATCH (p:Person {id: 'ada'}) SET p.role = 'manager'", expect=["people-in-acme"])
    inc = verdict.decide(R, {"complete": False, "misses": [{"clause": "degree"}]})
    assert inc["verdict"] == "INCOMPLETE" and inc["exit"] == 4
    assert verdict.decide(R, None)["verdict"] == "UNCHECKED"


def test_merge_key_replay_reproduces_creates_and_rel_deletes(store: Path, tmp_path: Path):
    w = ("MATCH (a:Person {id: 'ada'}) MATCH (i:Company {id: 'initech'}) CREATE (n:Person {id: 'noor', role: 'pm'}) "
         "CREATE (n)-[:WORKS_AT]->(i) WITH a MATCH (a)-[r:WORKS_AT]->() DELETE r")
    R = reh(store, tmp_path, w)
    assert R["replay_check"] == {"by_element_id": True, "by_merge_key": True}


def test_approval_rules(tmp_path: Path):
    with pytest.raises(PermissionError, match="only a PASS"):
        push.approve(tmp_path, "a" * 64, "HOLD", yes=True)
    with pytest.raises(PermissionError, match="person at a terminal"):
        push.approve(tmp_path, "a" * 64, "PASS", yes=False, stdin_tty=False)
    ap = push.approve(tmp_path, "b" * 64, "PASS", yes=True)
    assert ap["approved_by"] == "--yes" and json.loads((tmp_path / "approval.json").read_text())["record_sha256"] == "b" * 64


def test_record_opens_with_plain_relate(store: Path, tmp_path: Path):
    from dryrun import record

    R = reh(store, tmp_path, "MATCH (p:Person {id: 'grace'}) DETACH DELETE p", expect=["people-in-acme"])
    V = verdict.decide(R, {"complete": True})
    meta = {"id": "t", "created_at": "now", "relate_version": "1.4.0", "relate_cli_version": "x", "neo4j_image": "x",
            "machine": "x"}
    out = tmp_path / "record.rl"
    record.write_record(store, out, meta, R, V, QS)
    c = relate.connect(database=str(out), read_only=True)
    try:
        assert c.execute("MATCH (r:DryRunRecord) RETURN r.verdict AS v").fetchall()[0]["v"] == "HOLD"
        assert c.execute("MATCH (:DryRunWrite)-[:MAKES]->(c:DryRunChange) RETURN count(c) AS n").fetchall()[0]["n"] == 2
        assert c.execute("MATCH (:DryRunChange)-[:FLIPS]->(q:DryRunQuestion) RETURN q.id AS q").fetchall()[0]["q"] == \
            "people-in-acme"
        assert c.execute("MATCH (p:Person) RETURN count(p) AS n").fetchall()[0]["n"] == 2  # the slice as it was
    finally:
        c.close()


@pytest.mark.parametrize("run", ["cypherlite", "demo-hold", "demo"])
def test_replay_committed_runs_without_neo4j(run: str, capsys: pytest.CaptureFixture[str]):
    from dryrun.cli import main

    if not (ROOT / "runs" / run / "slice.rl").exists():
        pytest.skip(f"runs/{run} not committed yet")
    assert main(["replay", str(ROOT / "runs" / run)]) == 0
    assert "verdict same, change set same" in capsys.readouterr().out


def test_mcp_tools_and_annotations(tmp_path: Path):
    pytest.importorskip("mcp")
    import asyncio

    from dryrun import mcp_server

    app = mcp_server.build(mcp_server.Service(tmp_path / "none.env", ROOT / "pinned", tmp_path / "runs"))
    tools = {t.name: t for t in asyncio.run(app.list_tools())}
    assert set(tools) == {"rehearse", "push", "verify"}
    assert tools["push"].annotations.destructive_hint is True
    assert tools["rehearse"].annotations.destructive_hint is False


def test_footprint_unplaced_cross_clause_and_deletes():
    keys = {"Flag": ("id",), "Page": ("id",)}
    assert cypher.footprint("MATCH (n) WHERE n.stale = true SET n.stale = false", {}, keys).unplaced
    assert cypher.footprint("MATCH (a:Page|!Flag) SET a.x = 1", {}, keys).unplaced
    fp = cypher.footprint("MATCH (a:Page {id: 'x'}) MATCH (a)-[:L]->(b) MATCH (b)-[:L]->(c) SET c.x = 1", {}, keys)
    assert fp.length == 2 and not fp.unplaced
    fp2 = cypher.footprint("MATCH (a:Page {id: 'x'})-[:L]->(b) WITH b MATCH (b)-[:M]->(c) SET c.x = 1", {}, keys)
    assert fp2.length == 2 and fp2.types == {"L", "M"}
    fp3 = cypher.footprint("MATCH (f:Flag {id: 'q'}) WITH f MATCH (p:Page)-[d:DOCUMENTS]->(f) DELETE d "
                           "WITH f DETACH DELETE f", {}, keys)
    assert fp3.deleted_labels == {"Flag"}
    assert any("-[r]-" in s and "`Flag`" in s for s in cypher.pull_statements(fp3))
    assert cypher.footprint("MATCH (f:Flag) RETURN count(f)", {}, keys).unplaced == []  # count(f) is not a pattern


def test_footprint_keyword_touching_paren():
    keys = {"Person": ("id",)}
    for w in ("MATCH(n:Person {id: 1}) SET n.x = 1", "MERGE(a:Person {id: 1})", "OPTIONAL MATCH(p:Person) SET p.y = 2"):
        fp = cypher.footprint(w, {}, keys)
        assert fp.labels == {"Person"} and fp.anchors, w
    assert cypher.footprint("MATCH (n:Person) DETACH DELETE(n)", {}, keys).deleted_labels == {"Person"}
    assert cypher.footprint("SET x.y = 1", {}, keys).unplaced


def test_runaway_write_ends_hold_with_its_limit(store: Path, tmp_path: Path):
    """Error state: a write that runs past --write-timeout on the slice ends HOLD (never a hang), naming the limit."""
    slow = "MATCH (a) UNWIND range(1, 200000000) AS x WITH a, x WHERE x = -1 SET a.n = x"
    R = rehearse.rehearse(store, slow, {}, [], [], tmp_path, write_timeout=0.05)
    if not R.get("write_error"):
        pytest.skip("the write finished inside 50 ms on this machine")
    assert "timed out" in R["write_error"] and "--write-timeout" in R["write_error"]
    v = verdict.decide({**R, "slice_unchanged": True}, {"complete": True})
    assert v["verdict"] == "HOLD" and v["axes"] == ["write"]


def test_pull_refuses_a_non_empty_store(tmp_path: Path):
    """Error state: `relate pull` writes into an empty database only; dryrun refuses before calling it."""
    from dryrun import slice as slice_mod

    out = tmp_path / "slice.rl"
    out.write_bytes(b"not empty")
    with pytest.raises(FileExistsError, match="fresh store"):
        slice_mod.pull(tmp_path / "missing.env", ["MATCH (n) RETURN n"], out, None)
    assert out.read_bytes() == b"not empty"


def test_cli_neo4j_unreachable_exits_8(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """Error state: Neo4j does not answer -> exit 8 with what to do, nothing pulled."""
    from dryrun import cli

    env = tmp_path / "bad.env"
    env.write_text("NEO4J_URI=http://127.0.0.1:9\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=x\n")
    env.chmod(0o600)
    run = tmp_path / "run"
    rc = cli.main(["pull", "--env", str(env), "--write", "writes/demo-revised.cypher", "--out", str(run)])
    assert rc == 8
    assert "Neo4j did not answer" in capsys.readouterr().err
    assert not (run / "slice.rl").exists()


def test_guard_and_scanners_read_backtick_identifiers():
    """A backticked procedure is still a procedure; a `'` or `//` inside a backticked name is neither a string nor a
    comment (before: `it's` opened a string that hid the CALL, and `odd//name` cut the rest of the write off)."""
    for stmt in ("MATCH (a:Page {id: 's'}) CALL `apoc`.`create`.`addLabels`(a, ['X']) YIELD node RETURN node",
                 "CALL `db`.labels() YIELD label RETURN label",
                 "MATCH (n:`it's`) CALL apoc.do.when(true, 'x', '') YIELD value RETURN 'a'"):
        assert any("procedure" in r for r in cypher.guard(stmt)[0]), stmt
    fp = cypher.footprint("MATCH (a:Page {id: 'x'}) SET a.`odd//name` = 1 WITH a MATCH (b:Flag) SET b.z = 2", {},
                          {"Page": ("id",), "Flag": ("id",)})
    assert fp.labels == {"Page", "Flag"}
    assert cypher.split_statements("CREATE (:`a;b` {t: 1}); CREATE (:B)") == ["CREATE (:`a;b` {t: 1})", "CREATE (:B)"]
    assert cypher.footprint("MATCH (a:`My Label`) SET a.t = 1", {}, {}).labels == {"My Label"}
    assert cypher.guard("CALL { MATCH (n:Page) SET n.x = 1 }")[0] == []  # a subquery is not a procedure


def test_footprint_reports_a_node_pattern_it_cannot_read():
    """An inline `WHERE f(x)` inside a node pattern used to drop the pattern from the footprint without a trace, so the
    slice was chosen without its label and the rehearsal could PASS on a slice that held none of the matched nodes."""
    keys = {"Page": ("id",), "Term": ("id",)}
    fp = cypher.footprint("MATCH (t:Term {id: 'store'}) MATCH (p:Page WHERE toLower(p.id) STARTS WITH 'docs') "
                          "SET p.seen = true", {}, keys)
    assert any("cannot read" in u for u in fp.unplaced)
    fp2 = cypher.footprint("MATCH (p:Page WHERE p.id STARTS WITH 'docs') SET p.seen = true", {}, keys)
    assert fp2.labels == {"Page"} and not fp2.unplaced  # readable inline WHERE: whole-label anchor, no junk labels
    assert not cypher.footprint("MATCH (p:Page {id: toLower('X')}) SET p.y = 1", {}, keys).unplaced


class _StoreAsNeo4j:
    """A Relate store behind the `query()` interface coverage uses for Neo4j (the comparison side)."""

    def __init__(self, conn):
        self.conn = conn

    def query(self, q, params=None):
        rows = self.conn.execute(q, params or {}).fetchall()

        class R:
            values = [list(r.values()) for r in rows]

            def scalar(self):
                return self.values[0][0]
        return R()


def test_degree_check_composite_keys_and_unkeyed_nodes(tmp_path: Path):
    """Clause (2) compares composite-key nodes too, and a node with no merge key is a coverage miss (INCOMPLETE),
    never a silent skip: its degree on Neo4j cannot be compared."""
    from dryrun import coverage
    from dryrun.changeset import Change, Keyer, snapshot

    def mk(name: str, extra: bool) -> object:
        c = relate.connect(database=str(tmp_path / name))
        c.execute("CREATE (:Ver {pkg: 'relate', v: '1.4'})-[:NEXT]->(:Ver {pkg: 'relate', v: '1.5'}), (:Note {t: 'n'})")
        if extra:
            c.execute("MATCH (a:Ver {v: '1.4'}) CREATE (a)-[:NEXT]->(:Ver {pkg: 'relate', v: '2.0'})")
        return c

    slice_conn, full = mk("slice.rl", False), mk("full.rl", True)
    s0 = snapshot(slice_conn)
    keyer = Keyer({"Ver": ("pkg", "v")})
    ver = next(e for e, r in s0.nodes.items() if r.props.get("v") == "1.4")
    note = next(e for e, r in s0.nodes.items() if "Note" in r.labels)
    fp = cypher.footprint("MATCH (a:Ver {pkg: 'relate', v: '1.4'})-[:NEXT]->(b) SET b.seen = true", {}, keyer.keys)
    cov = coverage.Coverage()
    coverage.degrees(slice_conn, _StoreAsNeo4j(full), fp, [Change("PropSet", ver, "k", prop="seen")], s0, keyer, cov)
    assert [m["clause"] for m in cov.misses] == ["degree"] and cov.misses[0]["key"] == {"pkg": "relate", "v": "1.4"}
    cov2 = coverage.Coverage()
    coverage.degrees(slice_conn, _StoreAsNeo4j(full), fp, [Change("NodeDelete", note, "k")], s0, keyer, cov2)
    assert "unkeyed-node" in {m["clause"] for m in cov2.misses} and not cov2.complete


def test_guard_batched_transactions_and_admin_words_in_names():
    assert cypher.guard("CALL { WITH 1 AS x CREATE (:A) } IN 100 TRANSACTIONS")[0]
    assert cypher.guard("CALL { WITH 1 AS x CREATE (:A) } IN 4 CONCURRENT TRANSACTIONS OF 10 ROWS")[0]
    assert cypher.guard("SHOW CONSTRAINTS")[0] and cypher.guard("  GRANT ROLE r TO u")[0]
    for ok in ("MATCH (p:Page {id: 'x'}) SET p.show = true", "MATCH (p:Page {id: 'x'}) SET p.alter = 1, p.grant = 2"):
        assert cypher.guard(ok)[0] == [], ok
    fp = cypher.footprint("MERGE (n:Page {id: 'a\nb'}) SET n.x = 1", {}, {"Page": ("id",)})  # raw newline: no crash
    assert fp.labels == {"Page"}


def test_value_type_change_and_rel_property_updates_are_carried(store: Path, tmp_path: Path):
    """1 -> 1.0 is a change (the hash saw it, the change set did not); a relationship property update keeps its
    endpoints, so push can carry it and the merge-key replay reproduces it (two properties on one relationship)."""
    R = rehearse.rehearse(store, "MATCH (p:Person {id: 'ada'}) SET p.level = 1", {}, [], [], tmp_path / "a")
    c = relate.connect(database=str(tmp_path / "lv.rl"))
    c.execute("CREATE CONSTRAINT person_id FOR (n:Person) REQUIRE n.id IS UNIQUE")
    c.execute("CREATE (:Person {id: 'ada', level: 1})-[:KNOWS {since: 1}]->(:Person {id: 'bob'})")
    c.close()
    R = rehearse.rehearse(tmp_path / "lv.rl", "MATCH (p:Person {id: 'ada'}) SET p.level = 1.0", {}, [], [], tmp_path / "b")
    assert [ch["kind"] for ch in R["changes"]] == ["PropSet"] and R["replay_ok"]
    R = rehearse.rehearse(tmp_path / "lv.rl", "MATCH (:Person {id: 'ada'})-[r:KNOWS]->() SET r.since = 2, r.note = 'x'",
                          {}, [], [], tmp_path / "c")
    assert [ch["kind"] for ch in R["changes"]] == ["RelPropSet", "RelPropSet"]
    assert R["replay_check"] == {"by_element_id": True, "by_merge_key": True} and R["push_gap"] == []
    assert verdict.decide({**R}, {"complete": True})["verdict"] == "PASS"


def test_relationship_key_type_is_never_treated_as_carried(tmp_path: Path):
    """A relationship uniqueness constraint reaches the push-gap classifier (it never did: the branch was unreachable)."""
    c = relate.connect(database=str(tmp_path / "rk.rl"))
    c.execute("CREATE CONSTRAINT person_id FOR (n:Person) REQUIRE n.id IS UNIQUE")
    c.execute("CREATE CONSTRAINT knows_id FOR ()-[r:KNOWS]-() REQUIRE r.id IS UNIQUE")
    c.execute("CREATE (:Person {id: 'ada'}), (:Person {id: 'bob'})")
    c.close()
    R = rehearse.rehearse(tmp_path / "rk.rl", "MATCH (a:Person {id: 'ada'}), (b:Person {id: 'bob'}) "
                          "CREATE (a)-[:KNOWS {id: 'k1'}]->(b)", {}, [], [], tmp_path / "w")
    assert R["push_gap"] == [0] and "relationship-key type" in R["changes"][0]["push_reason"]


def test_label_add_of_a_keyed_label_without_its_key_value_is_not_carried(tmp_path: Path):
    c = relate.connect(database=str(tmp_path / "la.rl"))
    c.execute("CREATE CONSTRAINT user_email FOR (n:User) REQUIRE n.email IS UNIQUE")
    c.execute("CREATE CONSTRAINT admin_id FOR (n:Admin) REQUIRE n.id IS UNIQUE")
    c.execute("CREATE (:User {email: 'x@y'})")
    c.close()
    R = rehearse.rehearse(tmp_path / "la.rl", "MATCH (u:User {email: 'x@y'}) SET u:Admin", {}, [], [], tmp_path / "w")
    assert [ch["kind"] for ch in R["changes"]] == ["LabelAdd"] and R["push_gap"] == [0]
    assert "merge key the node has no value for" in R["changes"][0]["push_reason"]
    sub = cypher.substitute("MATCH (p:Page {id: $id}) SET p.`$id` = 1", {"id": "x"})
    assert sub == "MATCH (p:Page {id: 'x'}) SET p.`$id` = 1"  # `$id` inside an identifier is text, not a parameter


def test_a_label_places_a_variable_only_inside_its_scope():
    """A label on `n` in one statement (or before a WITH that drops `n`) used to place a bare `(n)` elsewhere: the slice
    was chosen for the keyed anchor alone and `MATCH (n) SET …` over the rest of the graph could PASS."""
    keys = {"Term": ("id",), "Page": ("id",), "Flag": ("id",)}
    for w in ("MATCH (n:Term {id: 'store'}) SET n.seen = true; MATCH (n) SET n.flag = true",
              "MATCH (t:Term {id: 'store'}) SET t.seen = true WITH 1 AS z MATCH (t) SET t.flag = true",
              "MATCH (t:Term {id: 'store'}) SET t.seen = true; MATCH (`n` {id: 'zz'}) SET `n`.seen = true",
              "MATCH (t:Term {id: 'store'}) CALL { MATCH (t) SET t.flag = true } RETURN 1"):
        assert cypher.footprint(w, {}, keys).unplaced, w
    for w in ("MATCH (a:Page {id: 'x'}) WITH a MATCH (a)-[:L]->(b:Flag) SET b.x = 1",
              "MATCH (a:Page {id: 'x'}) WHERE a.id STARTS WITH 'x' MATCH (a)-[:L]->(b) SET b.x = 1",
              "MATCH (a:Page {id: 'x'}), (f:Flag {id: 'y'}) WITH a, f, count(*) AS c MATCH (a)-[r:L]->(f) DELETE r"):
        assert not cypher.footprint(w, {}, keys).unplaced, w


def test_with_distinct_and_subquery_imports_keep_their_variables():
    keys = {"Capability": ("id",), "Surface": ("id",), "Page": ("id",)}
    fp = cypher.footprint("MERGE (c:Capability {id: 'w'}) WITH DISTINCT c UNWIND ['cli'] AS sid "
                          "MATCH (s:Surface {id: sid}) MERGE (c)-[:APPLIES_TO]->(s)", {}, keys)
    assert not fp.unplaced
    fp2 = cypher.footprint("MATCH (old:Page {id: 'a'}) CREATE (n:Page {id: 'b'}) WITH old, n "
                           "CALL { WITH old, n MATCH (old)-[r:L]->(o) CREATE (n)-[x:L]->(o) } RETURN n", {}, keys)
    assert not fp2.unplaced


def test_block_comment_keeps_words_apart_and_use_is_anchored():
    assert cypher.guard("LOAD/**/CSV FROM 'x' AS row CREATE (:A)")[0]
    assert cypher.guard("USE other MATCH (n) SET n.x = 1")[0]
    assert cypher.guard("MATCH (p:Page {id: 'x'}) SET p.use = 1 RETURN p.use AS u")[0] == []
