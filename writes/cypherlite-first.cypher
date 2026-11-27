// The bulk text fix for the request: "v1.2.0 renamed .cypherlite to .relate; fix the docs graph".
MATCH (s:Section) WHERE s.text CONTAINS '.cypherlite'
SET s.text = replace(s.text, '.cypherlite', '.relate')
