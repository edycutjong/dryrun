// Try it: document an existing flag from one more page (a new keyed relationship; push can carry it).
//   uv run dryrun replay runs/demo --write writes/try-link-page.cypher --expect flags-of-push
MATCH (p:Page {id: 'guides/neo4j/pull-from-neo4j'}) MATCH (f:Flag {id: 'push-batch-size'}) MERGE (p)-[:DOCUMENTS]->(f)
