"""Run store: SQLite for runs and the model-call ledger, plus one folder per run."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    status TEXT NOT NULL,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS locks (
    run_id TEXT NOT NULL,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (run_id, name)
);
CREATE TABLE IF NOT EXISTS model_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    stage TEXT NOT NULL,
    created_at REAL NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL NOT NULL
);
"""


class Store:
    def __init__(self, home: Path):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.runs_dir = self.home / "runs"
        self.runs_dir.mkdir(exist_ok=True)
        # timeout: several builds (the scale run) may write to the store at the same time
        self.db = sqlite3.connect(self.home / "emberforge.db", timeout=60, check_same_thread=False)
        self.db.executescript(SCHEMA)
        for column in ("cached_tokens", "reasoning_tokens"):  # added after the first release
            try:
                self.db.execute(f"ALTER TABLE model_calls ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # already there
        for column in ("author", "project", "kind"):  # who ran it, for which project, and how
            try:
                self.db.execute(f"ALTER TABLE runs ADD COLUMN {column} TEXT")
            except sqlite3.OperationalError:
                pass

    # runs -----------------------------------------------------------------
    def new_run(self) -> tuple[str, Path]:
        run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        run_dir = self.runs_dir / run_id
        run_dir.mkdir()
        self.db.execute(
            "INSERT INTO runs (id, created_at, status) VALUES (?, ?, ?)",
            (run_id, time.time(), "running"),
        )
        self.db.commit()
        return run_id, run_dir

    def tag_run(self, run_id: str, *, author: str | None = None, project: str | None = None,
                kind: str | None = None) -> None:
        self.db.execute("UPDATE runs SET author = COALESCE(?, author), project = COALESCE(?, project),"
                        " kind = COALESCE(?, kind) WHERE id = ?", (author, project, kind, run_id))
        self.db.commit()

    def list_runs(self) -> list[dict]:
        cols = ("id", "created_at", "status", "author", "project", "kind")
        return [dict(zip(cols, row)) for row in self.db.execute(
            f"SELECT {', '.join(cols)} FROM runs ORDER BY created_at")]

    def finish_run(self, run_id: str, status: str, summary: dict) -> None:
        self.db.execute(
            "UPDATE runs SET status = ?, summary = ? WHERE id = ?",
            (status, json.dumps(summary), run_id),
        )
        self.db.commit()

    # file locks (fingerprints kept outside the run folder) ------------------
    def save_lock(self, run_id: str, name: str, sha256: str) -> None:
        """Record a fingerprint once; a second lock of the same file is refused."""
        try:
            self.db.execute("INSERT INTO locks (run_id, name, sha256, created_at) VALUES (?, ?, ?, ?)",
                            (run_id, name, sha256, time.time()))
        except sqlite3.IntegrityError:
            raise ValueError(f"{name} is already locked for run {run_id}") from None
        self.db.commit()

    def get_locks(self, run_id: str) -> dict[str, str]:
        rows = self.db.execute("SELECT name, sha256 FROM locks WHERE run_id = ?", (run_id,)).fetchall()
        return dict(rows)

    # model-call ledger ----------------------------------------------------
    def record_call(self, run_id: str | None, stage: str, input_tokens: int,
                    output_tokens: int, cost_usd: float, cached_tokens: int = 0,
                    reasoning_tokens: int = 0) -> None:
        self.db.execute(
            "INSERT INTO model_calls (run_id, stage, created_at, input_tokens, output_tokens, cost_usd,"
            " cached_tokens, reasoning_tokens) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, stage, time.time(), input_tokens, output_tokens, cost_usd,
             cached_tokens, reasoning_tokens),
        )
        self.db.commit()

    def total_spent(self) -> float:
        (total,) = self.db.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM model_calls").fetchone()
        return float(total)

    def stage_costs(self, run_id: str) -> dict[str, float]:
        """Cost per stage for a run, with retry numbers folded in (spec-1 and spec-2 -> spec)."""
        out: dict[str, float] = {}
        for stage, cost in self.db.execute(
                "SELECT stage, cost_usd FROM model_calls WHERE run_id = ? ORDER BY id", (run_id,)):
            base, _, n = stage.rpartition("-")
            key = base if n.isdigit() and base else stage
            key = key.split(".", 1)[0]  # scenarios.2 (a batch) -> scenarios
            out[key] = round(out.get(key, 0.0) + cost, 6)
        return out

    def run_cost(self, run_id: str) -> dict:
        calls, tin, tout, cost = self.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0),"
            " COALESCE(SUM(cost_usd),0) FROM model_calls WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return {"calls": calls, "input_tokens": tin, "output_tokens": tout, "cost_usd": round(cost, 6)}
