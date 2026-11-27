#!/usr/bin/env bash
# Seed service for docker-compose.yml: load the Relate docs graph into the dryrun-neo4j container once,
# then print Neo4j's own counts. Runs inside the neo4j image (cypher-shell is on PATH there).
set -euo pipefail
HOST="${NEO4J_SEED_HOST:-neo4j://neo4j:7687}"
cs() { cypher-shell -a "$HOST" -u neo4j -p "$NEO4J_PASSWORD" --format plain "$@"; }

n=$(cs 'MATCH (n) RETURN count(n)' | tail -n 1)
if [ "$n" = "0" ]; then
  start=$(date +%s%N)
  cs -f /seed/docs-graph.seed.cypher >/dev/null
  end=$(date +%s%N)
  echo "seeded in $(( (end - start) / 1000000 )) ms"
else
  echo "already seeded ($n nodes), skipping"
fi
nodes=$(cs 'MATCH (n) RETURN count(n)' | tail -n 1)
rels=$(cs 'MATCH ()-[r]->() RETURN count(r)' | tail -n 1)
cons=$(cs 'SHOW CONSTRAINTS YIELD name RETURN count(name)' | tail -n 1)
echo "nodes=$nodes relationships=$rels constraints=$cons"
