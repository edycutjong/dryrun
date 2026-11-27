MATCH (f:Flag) RETURN f;
MATCH (c:Command) RETURN c;
MATCH (c:Command)-[h:HAS_FLAG]->(f:Flag) RETURN c, h, f;
MATCH (p:Page)-[d:DOCUMENTS]->(f:Flag) RETURN p, d, f
