// pinned: flags-of-push
// why: the push CLI reference and this graph come from the same CLI facts; a flag of push or one of its pages must not vanish from the graph unasked. Team convention, declared before any write: a flag with superseded_by set is retired and not listed.
// scope: MATCH (c:Command {id: 'push'})-[r:HAS_FLAG]->(f:Flag) RETURN c, r, f; MATCH (:Command {id: 'push'})-[:HAS_FLAG]->(f:Flag)<-[r:DOCUMENTS]-(p:Page) RETURN f, r, p
MATCH (:Command {id: 'push'})-[:HAS_FLAG]->(f:Flag) WHERE f.superseded_by IS NULL
OPTIONAL MATCH (p:Page)-[:DOCUMENTS]->(f)
WITH f, p ORDER BY p.id
RETURN f.id AS flag, f.flag AS name, collect(p.id) AS pages ORDER BY flag
