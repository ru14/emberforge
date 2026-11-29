from pathlib import Path

import pytest

from emberforge.quality import mutation as mu

SRC = '''from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
items = {}
next_id = 1


class In(BaseModel):
    name: str = Field(min_length=1, max_length=100)


def get(i, user):
    if i not in items:
        raise HTTPException(404, "missing")
    if items[i]["owner"] != user:
        raise HTTPException(status_code=403, detail="not yours")
    return items[i]


def listing(user):
    return [v for v in items.values() if v["owner"] == user]


def sell(i, n):
    items[i]["qty"] -= n
    return items[i]["qty"] + 0
'''


def site(op, index=0):
    return next(s for s in mu.find_sites(SRC) if s.operator == op and s.index == index)


@pytest.mark.parametrize("op, index, before, after", [
    ("remove check", 0, 'raise HTTPException(404, "missing")', None),
    ("flip comparison", 0, "if i not in items", "if i in items"),
    ("shift limit", 1, "max_length=100", "max_length=101"),
    ("shift limit", 0, "min_length=1", "min_length=0"),
    ("change error code", 1, "status_code=403", "status_code=400"),
    ("swap + and -", 0, 'items[i]["qty"] -= n', "items[i]['qty'] += n"),
    ("empty list", 0, "return [v for v", "return []"),
])
def test_each_operator(op, index, before, after):
    s = site(op, index)
    mutated = mu.apply_mutation(SRC, s)
    assert mutated != SRC and before in SRC
    if after:
        assert after in mutated
    if op == "remove check":
        assert "missing" not in mutated and "pass" in mutated
    compile(mutated, "mutant.py", "exec")  # always valid Python


def test_sites_are_found_for_every_operator():
    ops = {s.operator for s in mu.find_sites(SRC)}
    assert ops == set(mu.OPERATORS)


def test_choice_is_spread_and_deterministic():
    sites = mu.find_sites(SRC)
    a, b = mu.choose_sites(sites, 6), mu.choose_sites(list(reversed(sites)), 6)
    assert a == b and len(a) == 6
    assert {s.operator for s in a} == set(mu.OPERATORS)  # one of each before any repeats


def test_scoring_and_report(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text(SRC)

    def fake_tests(target: Path):
        code = (target / "main.py").read_text()
        if target == app:
            return True, []                     # the baseline passes
        if "max_length=101" in code:
            return True, []                     # survives: nothing tests 101 characters
        if "+= n" in code:
            return False, []                    # would not start
        return True, ["some test"]              # caught

    summary = mu.run_mutants(app, tmp_path / "work", fake_tests, limit=12, log=lambda m: None)
    outcomes = {r["description"]: r["outcome"] for r in summary["results"]}
    assert outcomes["`max_length=100` -> 101"] == "survived"
    assert summary["crashed"] >= 1 and summary["caught"] >= 3
    assert summary["score"] == pytest.approx(summary["caught"] / (summary["caught"] + summary["survived"]), abs=1e-4)
    md = mu.write(summary, tmp_path, "run-1").read_text()
    assert "Mutation score:" in md and "Surviving mutants" in md and "+    name: str = Field(min_length=1, max_length=101)" in md


def test_baseline_must_pass_first(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text(SRC)
    summary = mu.run_mutants(app, tmp_path / "w", lambda t: (True, ["already failing"]), log=lambda m: None)
    assert "does not pass its own tests" in summary["error"]
    assert "Not run" in mu.render_markdown(summary, "r")


def test_mutants_failing_code_checks_are_not_run(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text(SRC)
    monkeypatch.setattr(mu, "check_code", lambda src, require_app=True: ["forbidden"])
    ran = []
    summary = mu.run_mutants(app, tmp_path / "w", lambda t: (ran.append(t) or (True, [])), limit=3, log=lambda m: None)
    assert len(ran) == 1 and summary["invalid"] == 3 and summary["score"] is None  # only the baseline ran


def test_response_only_models_are_not_mutated():
    """Found on a real run: loosening a limit on the response model can never be caught."""
    src = SRC + '''

class Out(BaseModel):
    title: str = Field(max_length=100)


@app.get("/x", response_model=list[Out])
def route(body: In):
    return []
'''
    import ast
    assert mu._response_only_models(ast.parse(src)) == {"Out"}
    limits = [s.description for s in mu.find_sites(src) if s.operator == "shift limit"]
    assert "`max_length=100` -> 101" in limits      # In.name: used as a request body
    assert len(limits) == 2                          # Out.title skipped


def test_diff_shows_only_the_mutation(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text(SRC)  # double quotes, which ast.unparse turns into single quotes
    summary = mu.run_mutants(app, tmp_path / "w", lambda t: (True, [] if t == app else ["t"]), limit=1,
                             log=lambda m: None)
    diff = summary["results"][0]["diff"]
    assert len([l for l in diff.splitlines() if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]) <= 2
