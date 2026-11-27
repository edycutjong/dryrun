// pinned: prereq-push-guide
// why: the reading path a newcomer follows before the push guide
// scope: MATCH path = (:Page)-[:PREREQUISITE_OF*1..3]->(:Page {id: 'guides/neo4j/push-to-neo4j'}) RETURN path
MATCH (p:Page)-[:PREREQUISITE_OF*1..3]->(:Page {id: 'guides/neo4j/push-to-neo4j'})
RETURN DISTINCT p.id AS page ORDER BY page
