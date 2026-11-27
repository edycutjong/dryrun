"""`dryrun` command line. The subcommands (pull, rehearse, push, verify, demo) land with the core flow."""

from __future__ import annotations

import argparse
import sys

from dryrun import NEO4J_IMAGE, RELATE_VERSION, __version__


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dryrun", description="Rehearse an agent's Neo4j write in Relate before it lands.")
    p.add_argument(
        "--version",
        action="version",
        version=f"dryrun {__version__} (relate-db {RELATE_VERSION}, Neo4j image {NEO4J_IMAGE})",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(sys.argv[1:] if argv is None else argv)
    parser.print_help()
    return 0
