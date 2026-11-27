// pinned: examples-unknown-flag
// why: an example whose first line names a flag string no Flag node carries teaches a flag that does not exist
// scope: MATCH (f:Flag) RETURN f; MATCH (e:Example) WHERE e.first_line CONTAINS '--' RETURN e
MATCH (f:Flag) WITH collect(DISTINCT f.flag) AS known
MATCH (e:Example) WHERE e.first_line CONTAINS '--'
UNWIND [w IN split(e.first_line, ' ') WHERE w STARTS WITH '--' AND size(w) > 2 | split(w, '=')[0]] AS word
WITH e, word, known WHERE NOT word IN known
RETURN e.id AS example, word ORDER BY example, word
