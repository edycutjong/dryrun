// pinned: term-pages-store
// why: the retrieval answer for "what explains a store?"
// scope: MATCH (p:Page)-[r:USES_TERM]->(t:Term {id: 'store'}) RETURN p, r, t
MATCH (p:Page)-[:USES_TERM]->(:Term {id: 'store'})
RETURN p.id AS page ORDER BY page
