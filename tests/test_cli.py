import subprocess
import sys

from dryrun import NEO4J_IMAGE, RELATE_VERSION, __version__
from dryrun.cli import main


def test_version_line():
    out = subprocess.run([sys.executable, "-m", "dryrun", "--version"], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == f"dryrun {__version__} (relate-db {RELATE_VERSION}, Neo4j image {NEO4J_IMAGE})"


def test_no_args_prints_help(capsys):
    assert main([]) == 0
    assert "usage: dryrun" in capsys.readouterr().out


def test_relate_db_matches_pin():
    import importlib.metadata as md

    assert md.version("relate-db") == RELATE_VERSION
