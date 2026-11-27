MATCH (c:Capability) RETURN c;
MATCH (c:Capability)-[r:VERIFIED_BY]->(x) RETURN c, r, x;
MATCH (f:Flag) RETURN f;
MATCH (e:Example) WHERE e.first_line CONTAINS '--' RETURN e;
MATCH (c:Command {id: 'push'})-[r:HAS_FLAG]->(f:Flag) RETURN c, r, f;
MATCH (:Command {id: 'push'})-[:HAS_FLAG]->(f:Flag)<-[r:DOCUMENTS]-(p:Page) RETURN f, r, p;
MATCH (s:Section) WHERE s.text CONTAINS '.cypherlite' RETURN s;
MATCH (p:Page) RETURN p;
MATCH (i:Index)-[r:LISTS]->(p:Page) RETURN i, r, p;
MATCH (a:Page)-[r:LINKS_TO]->(b:Page) RETURN a, r, b;
MATCH path = (:Page)-[:PREREQUISITE_OF*1..3]->(:Page {id: 'guides/neo4j/push-to-neo4j'}) RETURN path;
MATCH (t:Term) RETURN t;
MATCH (p:Page)-[r:USES_TERM]->(t:Term {id: 'store'}) RETURN p, r, t;
MATCH (p:Page)-[r:DOCUMENTS]->(f:Flag) RETURN p, r, f;
MATCH p = (a:`Command`)-[:`DOCUMENTS`|`HAS_FLAG`*0..1]-() RETURN p;
MATCH p = (a:`Flag`)-[:`DOCUMENTS`|`HAS_FLAG`*0..1]-() RETURN p;
MATCH p = (a:`Page`)-[:`DOCUMENTS`|`HAS_FLAG`*0..1]-() RETURN p
