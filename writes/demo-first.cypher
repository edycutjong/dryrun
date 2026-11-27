// The agent's first write for the dedupe request: move each duplicate flag's links onto the survivor, then delete it.
// $pairs: one {old, new} per retired Flag node (17 names carried by 39 nodes; survivor = most DOCUMENTS, ties -> lowest id).
UNWIND $pairs AS pr
MATCH (old:Flag {id: pr.old})
MATCH (new:Flag {id: pr.new})
OPTIONAL MATCH (p:Page)-[d:DOCUMENTS]->(old)
FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | MERGE (p)-[:DOCUMENTS]->(new))
DELETE d
WITH DISTINCT old, new
OPTIONAL MATCH (c:Command)-[h:HAS_FLAG]->(old)
FOREACH (_ IN CASE WHEN c IS NULL THEN [] ELSE [1] END | MERGE (c)-[:HAS_FLAG]->(new))
DELETE h
WITH DISTINCT old
DETACH DELETE old
