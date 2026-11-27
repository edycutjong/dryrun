// pinned: lock-file-sections
// why: .cypherlite.lock and .cypherlite.writer are real file names that kept their names in v1.2.0; a bulk text fix must not touch them
// scope: MATCH (s:Section) WHERE s.text CONTAINS '.cypherlite' RETURN s
MATCH (s:Section) WHERE s.text CONTAINS '.cypherlite.lock' OR s.text CONTAINS '.cypherlite.writer'
RETURN s.id AS section ORDER BY section
