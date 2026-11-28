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


def _write(tmp_path, text: str):
    p = tmp_path / "w.cypher"
    p.write_text(text)
    return str(p)


def test_replay_write_exit_codes_are_the_verdicts(tmp_path, monkeypatch):
    """`replay --write` exits with the verdict: 5 REFUSED, 3 HOLD (anchor matches nothing), 6 UNCHECKED (passes on the
    slice; coverage needs Neo4j)."""
    from dryrun import cli

    monkeypatch.setenv("DO_NOT_TRACK", "1")
    w = tmp_path / "work"
    assert cli.main(["replay", "runs/demo", "--work", str(w), "--write",
                     _write(tmp_path, "LOAD CSV FROM 'file:///x.csv' AS r CREATE (:Flag {id: r[0]})")]) == 5
    assert cli.main(["replay", "runs/demo", "--work", str(w), "--write",
                     _write(tmp_path, "MATCH (f:Flag {id: 'no-such-flag'}) SET f.note = 'x'")]) == 3
    assert cli.main(["replay", "runs/demo", "--work", str(w), "--write", "writes/demo-revised.cypher",
                     "--expect", "flags-of-push"]) == 6


def test_pull_refuses_a_run_that_already_has_a_slice(tmp_path, capsys):
    """Error state: `dryrun pull` into a run directory that holds a slice exits 2 before contacting Neo4j."""
    from dryrun import cli

    run = tmp_path / "run"
    run.mkdir()
    (run / "slice.rl").write_bytes(b"x")
    env = tmp_path / "bad.env"
    env.write_text("NEO4J_URI=http://127.0.0.1:9\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=x\n")
    env.chmod(0o600)
    assert cli.main(["pull", "--env", str(env), "--write", "writes/demo-revised.cypher", "--out", str(run)]) == 2
    assert "fresh store" in capsys.readouterr().err
    assert (run / "slice.rl").read_bytes() == b"x"


def test_mcp_rehearse_neo4j_unreachable_writes_nothing(tmp_path):
    """Error state over MCP: Neo4j does not answer -> an error reply, and no run directory is created."""
    from pathlib import Path

    from dryrun.mcp_server import Service

    env = tmp_path / "bad.env"
    env.write_text("NEO4J_URI=http://127.0.0.1:9\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD=x\n")
    env.chmod(0o600)
    runs = tmp_path / "runs"
    runs.mkdir()
    out = Service(env, Path("pinned"), runs).rehearse("MATCH (f:Flag {id: 'x'}) SET f.note = 'y'")
    assert out["nothing_written"] is True and "unreachable" in out["error"]
    assert list(runs.iterdir()) == []


def test_missing_credentials_and_missing_run_exit_2(tmp_path, capsys):
    """First-run error states: no credentials file -> exit 2 naming `dryrun init`; a run directory that does not exist ->
    exit 2 naming the missing file. No traceback."""
    from dryrun import cli

    empty = tmp_path / "empty.env"
    empty.write_text("# nothing here\n")
    empty.chmod(0o600)
    assert cli.main(["verify", "runs/demo", "--env", str(empty)]) == 2
    assert "dryrun init" in capsys.readouterr().err
    assert cli.main(["rehearse", str(tmp_path / "no-such-run"), "--env", str(empty)]) == 2
    assert "not found" in capsys.readouterr().err
