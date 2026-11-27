// Try it: retire one flag additively (push can carry this). Edit the id and re-run:
//   uv run dryrun replay runs/demo --write writes/try-retire-flag.cypher --expect flags-of-push
MATCH (f:Flag {id: 'push-batch-size'}) SET f.superseded_by = 'push-batch-size-v2'
