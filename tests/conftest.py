import pytest

from dryrun.neo4j_http import Neo4j, read_env


@pytest.fixture(scope="session")
def neo4j():
    try:
        db = Neo4j(read_env(), timeout=5)
        db.query("RETURN 1")
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Neo4j not reachable ({type(e).__name__}): run `docker compose up -d neo4j && docker compose up seed`")
    yield db
    db.close()


@pytest.fixture()
def seeded(neo4j):
    """Neo4j at the seed (4,285 nodes / 9,442 relationships); a finished `dryrun demo` leaves its push on the graph."""
    n = neo4j.query("MATCH (n) RETURN count(n)").scalar()
    r = neo4j.query("MATCH ()-[r]->() RETURN count(r)").scalar()
    if (n, r) != (4285, 9442):
        pytest.skip(f"Neo4j is off the seed ({n} nodes / {r} relationships): docker compose down -v && docker compose up -d")
    return neo4j
