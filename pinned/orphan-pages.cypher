// pinned: orphan-pages
// why: a page that no index lists and no page links to is invisible to readers and to a RAG crawler
// scope: MATCH (p:Page) RETURN p; MATCH (i:Index)-[r:LISTS]->(p:Page) RETURN i, r, p; MATCH (a:Page)-[r:LINKS_TO]->(b:Page) RETURN a, r, b
MATCH (p:Page)
WHERE NOT EXISTS { MATCH (:Index)-[:LISTS]->(p) } AND NOT EXISTS { MATCH (:Page)-[:LINKS_TO]->(p) }
RETURN p.id AS page ORDER BY page
