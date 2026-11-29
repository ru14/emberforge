"""Regression tracking: did a repair break anything that passed before it?

Tests are matched by (kind, id) across rounds. A repair is kept if it breaks nothing and
leaves at least as many tests passing, or if it passes strictly more tests overall without
breaking any contract test (see Comparison.keep). Otherwise the app is restored from the best
round's snapshot. Either way the next repair is told what broke. The best round, not the last
one, is what the run reports.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ..schemas import SuiteResult


def _key(t) -> tuple[str, str]:
    return (t.kind, t.id)


@dataclass
class Comparison:
    fixed: list[str] = field(default_factory=list)      # failed before, pass now
    regressed: list[str] = field(default_factory=list)  # passed before, fail now
    still_failing: list[str] = field(default_factory=list)
    passed_before: int = 0
    passed_after: int = 0

    @property
    def keep(self) -> bool:
        """Keep the repair if it is no worse, or if it is a clear net gain that keeps the API.

        - Nothing broke and at least as many pass: keep.
        - Some tests broke, but strictly more pass overall and no contract test broke (the API
          still matches the locked spec): keep, and tell the next repair what broke. Rejecting
          a repair that took 42 passing tests to 75 because 4 broke left runs far worse off.
        - Otherwise (a net loss, no gain, or API drift): roll back.
        """
        if not self.regressed:
            return self.passed_after >= self.passed_before
        if any(r.startswith("[contract]") for r in self.regressed):
            return False
        return self.passed_after > self.passed_before


def compare(before: SuiteResult, after: SuiteResult) -> Comparison:
    was = {_key(t): t.outcome == "passed" for t in before.tests}
    now = {_key(t): t.outcome == "passed" for t in after.tests}
    c = Comparison(passed_before=before.passed, passed_after=after.passed)
    for key, passing in now.items():
        label = f"[{key[0]}] {key[1]}"
        if passing and was.get(key) is False:
            c.fixed.append(label)
        elif not passing and was.get(key) is True:
            c.regressed.append(label)
        elif not passing:
            c.still_failing.append(label)
    for key, passing in was.items():  # a test that passed and then vanished also counts
        if passing and key not in now:
            c.regressed.append(f"[{key[0]}] {key[1]} (no longer reported)")
    return c


def snapshot(app_dir: Path, dest: Path) -> Path:
    """Copy the app as it is now; returns the snapshot folder."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(app_dir, dest, ignore=shutil.ignore_patterns("__pycache__"))
    return dest


def restore(snapshot_dir: Path, app_dir: Path) -> None:
    """Put the app back exactly as it was in the snapshot."""
    shutil.rmtree(app_dir)
    shutil.copytree(snapshot_dir, app_dir)
