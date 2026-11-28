# Security policy

## Supported versions

Only the latest release and `main` receive fixes.

| Version | Supported |
|---|---|
| 0.1.x | yes |

## Reporting a vulnerability

Please report privately through GitHub: Security tab → "Report a vulnerability" on this repository. Do not open a public
issue for a vulnerability. Include what you ran, what you expected and what happened. You can expect an acknowledgement
within a few days; this is a small project maintained by one person.

## Scope notes

- Dry run writes only to the Neo4j you point it at and only after an explicit approve. The Docker Neo4j in
  `docker-compose.yml` binds loopback ports and uses a demo password from `.env.example`; do not expose it.
- The browser tab runs entirely client-side; it sends nothing anywhere.
- Relate telemetry is on by default upstream; this repository sets `DO_NOT_TRACK=1` in its own scripts and CI.
