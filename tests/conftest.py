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
