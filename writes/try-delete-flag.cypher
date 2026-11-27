// Try it: delete a flag outright. Rehearsal shows what changes and that push cannot carry a delete.
//   uv run dryrun replay runs/demo --write writes/try-delete-flag.cypher --expect flags-of-push
MATCH (f:Flag {id: 'push-batch-size'}) DETACH DELETE f
