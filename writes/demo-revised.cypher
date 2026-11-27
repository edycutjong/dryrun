// The additive revision: the same links onto the survivor, the duplicate marked superseded_by, nothing deleted.
UNWIND $pairs AS pr
MATCH (old:Flag {id: pr.old})
MATCH (new:Flag {id: pr.new})
OPTIONAL MATCH (p:Page)-[:DOCUMENTS]->(old)
FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END | MERGE (p)-[:DOCUMENTS]->(new))
WITH DISTINCT old, new
OPTIONAL MATCH (c:Command)-[:HAS_FLAG]->(old)
FOREACH (_ IN CASE WHEN c IS NULL THEN [] ELSE [1] END | MERGE (c)-[:HAS_FLAG]->(new))
WITH DISTINCT old, new
SET old.superseded_by = new.id
