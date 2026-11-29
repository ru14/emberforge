import copy
import importlib.util
from pathlib import Path

import pytest

from emberforge.schemas import SuiteResult, TestResult
from emberforge.testforge import regression
from emberforge.validation.contract_validator import check_running
from emberforge.validation.quality_gate import decide

ROOT = Path(__file__).resolve().parents[1]


def suite(*outcomes, kind="scenario", name="s") -> SuiteResult:
    return SuiteResult(suite=name, tests=[TestResult(id=f"t{i}", kind=kind, outcome=o)
                                          for i, o in enumerate(outcomes)])


PASS2, FAIL1 = suite("passed", "passed"), suite("passed", "failed")


# quality gate ------------------------------------------------------------------------
@pytest.mark.parametrize("visible, hidden, locks, contract, status, needle", [
    (PASS2, PASS2, True, True, "verified", "never saw them"),
    (PASS2, PASS2, None, False, "verified", "not checked against one"),
    (PASS2, FAIL1, True, True, "visible-only", "held-out"),
    (PASS2, SuiteResult(suite="h"), True, True, "visible-only", "no hidden tests"),
    (FAIL1, PASS2, True, True, "failing", "1 of 2 visible tests failed (1 scenario)"),
    (PASS2, PASS2, False, True, "failing", "changed after they were locked"),
    (SuiteResult(suite="v"), PASS2, True, True, "failing", "No visible tests"),
])
def test_gate_decisions(visible, hidden, locks, contract, status, needle):
    gate = decide(visible=visible, hidden=hidden, locks_ok=locks, contract_checked=contract)
    assert gate.status == status
    assert any(needle in r for r in gate.reasons), gate.reasons


def test_gate_names_failing_kinds():
    mixed = SuiteResult(suite="v", tests=[TestResult(id="a", kind="contract", outcome="failed"),
                                          TestResult(id="b", kind="schema", outcome="error"),
                                          TestResult(id="c", kind="scenario", outcome="passed")])
    assert "(1 contract, 1 schema)" in decide(visible=mixed, hidden=PASS2).reasons[0]


# regression --------------------------------------------------------------------------
def test_compare_finds_fixed_and_regressed():
    before = suite("passed", "failed", "failed")
    after = suite("failed", "passed", "failed")
    c = regression.compare(before, after)
    assert c.fixed == ["[scenario] t1"] and c.regressed == ["[scenario] t0"]
    assert c.still_failing == ["[scenario] t2"] and not c.keep


def test_keep_requires_no_regressions_and_no_loss():
    assert regression.compare(suite("failed", "failed"), suite("passed", "failed")).keep
    assert regression.compare(suite("passed"), suite("passed")).keep
    vanished = regression.compare(suite("passed", "passed"), suite("passed"))
    assert vanished.regressed == ["[scenario] t1 (no longer reported)"] and not vanished.keep


def test_snapshot_and_restore(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("v1")
    snap = regression.snapshot(app, tmp_path / "snap")
    (app / "main.py").write_text("v2")
    (app / "extra.py").write_text("new")
    regression.restore(snap, app)
    assert (app / "main.py").read_text() == "v1" and not (app / "extra.py").exists()


# contract test against the running app ---------------------------------------------------
def sample_spec() -> dict:
    s = importlib.util.spec_from_file_location("sample_for_contract", ROOT / "examples/todo_api/app/main.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m.app.openapi()


def test_matching_app_passes():
    spec = sample_spec()
    results = check_running(spec, spec)
    assert all(r.outcome == "passed" for r in results) and len(results) == 7


def mutate(fn):
    live = copy.deepcopy(sample_spec())
    fn(live)
    return {r.id: r.message for r in check_running(sample_spec(), live) if r.outcome != "passed"}


def test_type_drift_is_caught():
    def id_to_string(live):
        live["components"]["schemas"]["Todo"]["properties"]["id"] = {"type": "string"}
    failed = mutate(id_to_string)
    assert "field 'id' is string, the spec says integer" in failed["POST /todos"]
    assert "GET /todos" in failed  # list items are compared too


@pytest.mark.parametrize("change, op, needle", [
    (lambda l: l["paths"].pop("/health"), "GET /health", "the endpoint is missing"),
    (lambda l: l["paths"]["/todos"].__setitem__("put", {"responses": {"200": {"description": "x"}}}),
     "no endpoints beyond the spec", "PUT /todos"),
    (lambda l: l["paths"]["/todos"]["post"].pop("security"), "POST /todos", "does not require authentication"),
    (lambda l: l["paths"]["/todos/{todo_id}"]["delete"]["responses"].pop("403"),
     "DELETE /todos/{todo_id}", "does not declare the 403"),
    (lambda l: l["paths"]["/todos"]["post"]["responses"].__setitem__(
        "200", l["paths"]["/todos"]["post"]["responses"].pop("201")), "POST /todos", "the spec says 201"),
    (lambda l: l["components"]["schemas"]["TodoIn"].__setitem__("required", ["title", "done"]),
     "POST /todos", "requires ['done'], which the spec makes optional"),
])
def test_contract_drift_is_caught(change, op, needle):
    failed = mutate(change)
    assert needle in failed.get(op, ""), failed


def test_contract_does_not_compare_bodies_on_204():
    locked = sample_spec()
    locked["paths"]["/todos/{todo_id}"]["delete"]["responses"]["204"]["content"] = {
        "application/json": {"schema": {"type": "object", "properties": {"id": {"type": "integer"}}}}}
    failed = {r.id: r.message for r in check_running(locked, sample_spec()) if r.outcome != "passed"}
    assert "DELETE /todos/{todo_id}" not in failed, failed


def test_net_gain_is_kept_unless_the_contract_breaks():
    before = suite("passed", "failed", "failed", "failed")
    after = suite("failed", "passed", "passed", "passed")
    assert regression.compare(before, after).keep
    contract_before = SuiteResult(suite="b", tests=[TestResult(id="c", kind="contract", outcome="passed"),
                                                    TestResult(id="s1", kind="scenario", outcome="failed"),
                                                    TestResult(id="s2", kind="scenario", outcome="failed")])
    contract_after = SuiteResult(suite="a", tests=[TestResult(id="c", kind="contract", outcome="failed"),
                                                   TestResult(id="s1", kind="scenario", outcome="passed"),
                                                   TestResult(id="s2", kind="scenario", outcome="passed")])
    assert not regression.compare(contract_before, contract_after).keep  # API drift is never kept


def test_loosened_limits_are_drift():
    """Found by the whiteboard build: a repair changed book_id's minimum from 1 to 0 to fit a bad test."""
    def loosen(live):
        live["components"]["schemas"]["TodoIn"]["properties"]["title"]["maxLength"] = 101
    failed = mutate(loosen)
    assert "field 'title' has maxLength 101, the spec says 100" in failed["POST /todos"]


def test_limits_enforced_in_code_are_not_flagged():
    def drop_limit(live):  # the app checks the length in code instead of declaring it
        live["components"]["schemas"]["TodoIn"]["properties"]["title"].pop("maxLength")
    assert "POST /todos" not in mutate(drop_limit)
