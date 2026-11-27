// pinned: undocumented-flags
// why: every CLI flag must be documented by at least one page
// scope: MATCH (f:Flag) RETURN f; MATCH (p:Page)-[r:DOCUMENTS]->(f:Flag) RETURN p, r, f
MATCH (f:Flag) WHERE NOT EXISTS { MATCH (:Page)-[:DOCUMENTS]->(f) }
RETURN f.id AS flag ORDER BY flag
