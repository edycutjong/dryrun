// pinned: see-also-resolves
// why: Term.see is a page id stored as a string; deleting or renaming a page breaks it without any relationship changing
// scope: MATCH (t:Term) RETURN t; MATCH (p:Page) RETURN p
MATCH (t:Term) WHERE t.see IS NOT NULL AND NOT EXISTS { MATCH (p:Page) WHERE p.id = t.see }
RETURN t.id AS term, t.see AS see ORDER BY term
