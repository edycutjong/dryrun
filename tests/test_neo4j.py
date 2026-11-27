import pytest

pytestmark = pytest.mark.neo4j


def test_seeded_counts(seeded):
    neo4j = seeded
    assert neo4j.query("MATCH (n) RETURN count(n)").scalar() == 4285
    assert neo4j.query("MATCH ()-[r]->() RETURN count(r)").scalar() == 9442
    assert len(neo4j.query("SHOW CONSTRAINTS YIELD name RETURN name").values) == 11


def test_explicit_transaction_rolls_back(neo4j):
    tx = neo4j.tx()
    r = tx.run("CREATE (x:DryRunProbe {id: 'probe'}) RETURN x.id")
    assert r.values == [["probe"]] and r.counters["nodesCreated"] == 1
    tx.rollback()
    assert neo4j.query("MATCH (x:DryRunProbe) RETURN count(x)").scalar() == 0
