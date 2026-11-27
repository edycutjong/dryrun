"""Neo4j over the HTTP Query API v2: the same transport, credentials file and URI rules relate pull/push use.

Reads `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` from an env file in the `KEY=VALUE` format
of Aura's credentials file (default `~/.config/dryrun/neo4j.env`), or from the process environment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

DEFAULT_ENV = Path.home() / ".config" / "dryrun" / "neo4j.env"
KEYS = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE")


class Neo4jError(RuntimeError):
    def __init__(self, errors: list[dict[str, Any]]):
        self.errors = errors
        super().__init__("; ".join(f"{e.get('code')}: {e.get('message')}" for e in errors))


def read_env(path: str | os.PathLike[str] | None = None) -> dict[str, str]:
    """Credentials from the env file (if it exists) overlaid on nothing else; falls back to the process environment."""
    p = Path(path) if path else DEFAULT_ENV
    out: dict[str, str] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("'\"")
    else:
        out = {k: os.environ[k] for k in KEYS if k in os.environ}
    out.setdefault("NEO4J_DATABASE", "neo4j")
    for k in KEYS[:3]:
        if not out.get(k):
            raise KeyError(f"{k} missing from {p if p.exists() else 'the environment'}")
    return out


@dataclass
class Result:
    fields: list[str]
    values: list[list[Any]]
    counters: dict[str, Any]

    def rows(self) -> list[dict[str, Any]]:
        return [dict(zip(self.fields, v, strict=True)) for v in self.values]

    def scalar(self) -> Any:
        return self.values[0][0]


class Neo4j:
    """A small Query API client. `query()` is one auto-commit statement; `tx()` opens an explicit transaction."""

    def __init__(self, env: dict[str, str] | None = None, timeout: float = 60.0):
        env = env or read_env()
        uri = env["NEO4J_URI"].rstrip("/")
        u = urlparse(uri)
        if u.scheme not in ("http", "https"):
            raise ValueError(f"NEO4J_URI must be the http(s) Query API address, got {u.scheme}://")
        self.base = f"{uri}/db/{env.get('NEO4J_DATABASE', 'neo4j')}/query/v2"
        self.client = httpx.Client(auth=(env["NEO4J_USERNAME"], env["NEO4J_PASSWORD"]), timeout=timeout)

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> Neo4j:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def _parse(r: httpx.Response) -> Result:
        body = r.json() if r.content else {}
        if body.get("errors"):
            raise Neo4jError(body["errors"])
        r.raise_for_status()
        data = body.get("data", {})
        return Result(data.get("fields", []), data.get("values", []), body.get("counters", {}))

    def query(self, statement: str, parameters: dict[str, Any] | None = None) -> Result:
        payload: dict[str, Any] = {"statement": statement, "includeCounters": True}
        if parameters:
            payload["parameters"] = parameters
        return self._parse(self.client.post(self.base, json=payload))

    def tx(self) -> Tx:
        r = self.client.post(f"{self.base}/tx", json={"statement": "RETURN 1"})
        body = r.json()
        if body.get("errors"):
            raise Neo4jError(body["errors"])
        tx_id = body["transaction"]["id"]
        affinity = r.headers.get("neo4j-cluster-affinity")
        return Tx(self, tx_id, affinity)


class Tx:
    """An explicit Query API transaction: `POST …/tx/<id>` per statement, then `commit()` or `rollback()`."""

    def __init__(self, db: Neo4j, tx_id: str, affinity: str | None):
        self.db, self.id = db, tx_id
        self.headers = {"neo4j-cluster-affinity": affinity} if affinity else {}
        self.open = True

    def run(self, statement: str, parameters: dict[str, Any] | None = None) -> Result:
        payload: dict[str, Any] = {"statement": statement, "includeCounters": True}
        if parameters:
            payload["parameters"] = parameters
        return Neo4j._parse(self.db.client.post(f"{self.db.base}/tx/{self.id}", json=payload, headers=self.headers))

    def commit(self) -> None:
        r = self.db.client.post(f"{self.db.base}/tx/{self.id}/commit", json={}, headers=self.headers)
        self.open = False
        Neo4j._parse(r)

    def rollback(self) -> None:
        r = self.db.client.delete(f"{self.db.base}/tx/{self.id}", headers=self.headers)
        self.open = False
        if r.content:
            Neo4j._parse(r)
