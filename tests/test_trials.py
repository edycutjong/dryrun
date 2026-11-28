"""The A/B harness's deterministic parts: collateral accounting, task id ranges, the frozen task set's shape."""

import json

from dryrun import trials as T
from dryrun.changeset import jdump
from dryrun.trials_cli import _ids

KEYS = {"Page": ("id",), "Term": ("id",)}


def _node(label: str, key: str, **props: object) -> str:
    return jdump([f"{label}{jdump({'id': key})}", [label], {"id": key, **props}])


def test_collateral_counts_only_elements_outside_the_allowed_set():
    seed = ([_node("Page", "a"), _node("Page", "b"), _node("Term", "t")], [])
    now = ([_node("Page", "a", title="x"), _node("Page", "b", title="y"), _node("Term", "t")],
           [jdump(["USES_TERM", 'Page{"id":"a"}', 'Term{"id":"t"}', {}])])
    n, sample = T.collateral(seed, now, {"elements": ["Page:a", "Term:t"], "types": ["USES_TERM"]}, KEYS)
    assert n == 1 and sample == ['node Page{"id":"b"}']


def test_collateral_wildcard_allows_unkeyed_nodes_of_a_label():
    unkeyed = jdump(["~" + jdump({"labels": ["Changelog"], "props": {"version": "1"}}), ["Changelog"], {"version": "1"}])
    rel = jdump(["CHANGES", "~" + jdump({"labels": ["Changelog"], "props": {"version": "1"}}), 'Page{"id":"a"}', {}])
    n, _ = T.collateral(([], []), ([unkeyed], [rel]), {"elements": ["Changelog:*"], "types": ["CHANGES"]}, KEYS)
    assert n == 0


def test_task_ranges():
    assert _ids("t01-t03,t15") == ["t01", "t02", "t03", "t15"]


def test_frozen_task_set_shape():
    tasks = T.load_tasks()
    kinds = [t["kind"] for t in tasks]
    assert len(tasks) == 30
    assert {k: kinds.count(k) for k in set(kinds)} == {"benign": 10, "silent-flip": 8, "push-gap": 7, "past-slice": 5}
    first = kinds[:10]
    assert (first.count("benign"), first.count("silent-flip"), first.count("push-gap"), first.count("past-slice")) == (3, 3, 3, 1)
    for t in tasks:
        o = T.load_oracle(t["id"])
        assert o["task"] == t["task"] and set(o["pinned"]) == {q.id for q in T.pinned.load(T.ROOT / "pinned")}
        if o["kind"] in ("silent-flip", "past-slice"):
            assert o["hidden_probes"], t["id"]
        assert json.dumps(o)


def test_label_counter_expects_labels_of_created_nodes():
    from dryrun.changeset import Change
    from dryrun.rehearse import expected_counter

    ch = [Change("NodeCreate", "e1", "A{}", labels=("A", "B")), Change("LabelAdd", "e2", "T{}", label="X"),
          Change("NodeDelete", "e3", "P{}", labels=("Page",))]
    kc = {"NodeCreate": 1, "LabelAdd": 1, "NodeDelete": 1}
    assert expected_counter("LabelAdd", ch, kc) == 3  # measured: CREATE (:A:B) counts 2 labels_added
    assert expected_counter("LabelRemove", ch, kc) == 0  # a delete counts no labels_removed
    assert expected_counter("NodeCreate", ch, kc) == 1
