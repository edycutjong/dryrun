// pinned: capabilities-unverified
// why: every catalogued capability must point at a recorded proof
// scope: MATCH (c:Capability) RETURN c; MATCH (c:Capability)-[r:VERIFIED_BY]->(x) RETURN c, r, x
MATCH (c:Capability) WHERE NOT EXISTS { MATCH (c)-[:VERIFIED_BY]->() }
RETURN c.id AS capability ORDER BY capability
