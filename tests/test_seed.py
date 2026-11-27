import hashlib
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("strip_seed", ROOT / "scripts" / "strip_seed.py")
strip_seed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(strip_seed)


def test_source_is_the_published_graph():
    raw = (ROOT / "data" / "docs-graph.cypher").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == strip_seed.SOURCE_SHA256


def test_committed_seed_is_the_stripped_source():
    src = (ROOT / "data" / "docs-graph.cypher").read_text(encoding="utf-8")
    kept = strip_seed.strip(src)
    assert len(strip_seed.split_statements(src)) == 84
    assert len(kept) == 63  # 11 constraints + 52 UNWIND batches; 18 embedding statements and 3 indexes dropped
    seed = (ROOT / "data" / "docs-graph.seed.cypher").read_text(encoding="utf-8")
    header, body = seed.split("\n", 2)[:2], seed.split("\n", 2)[2]
    assert all(h.startswith("// ") for h in header)
    assert body == "".join(s + "\n" for s in kept)
    # (the docs' own text quotes `embedding = vector(` in code samples, so test statements, not substrings)
    assert all(strip_seed.keep(s) for s in strip_seed.split_statements(body))
    assert not any(s.startswith("UNWIND") and "SET s.embedding = vector(" in s[-80:] for s in kept)
