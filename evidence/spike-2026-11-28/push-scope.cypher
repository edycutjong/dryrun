MATCH (n:`Flag`) WHERE n.`id` IN ["push-allow-plaintext", "push-query"] RETURN n;
UNWIND [["push", "pull-allow-plaintext"], ["push", "pull-query"]] AS k MATCH (a:`Command` {`id`: k[0]})-[r:`HAS_FLAG`]->(b:`Flag` {`id`: k[1]}) RETURN a, r, b;
UNWIND [["reference/cli/push", "pull-allow-plaintext"], ["reference/cli/push", "pull-query"]] AS k MATCH (a:`Page` {`id`: k[0]})-[r:`DOCUMENTS`]->(b:`Flag` {`id`: k[1]}) RETURN a, r, b
