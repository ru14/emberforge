import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from emberforge.schemas import Scenario, ScenarioFile, SuiteResult, TestResult
from emberforge.testforge import scenarios as sc
from emberforge.testforge.runner import clean_message

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "todo_api" / "scenarios.json"


def scenario(name, **kw):
    return Scenario(name=name, steps=[{"method": "GET", "path": "/"}], **kw)


# visible / hidden split --------------------------------------------------------------
def test_split_is_stable_and_overridable():
    s = [scenario(f"s{i}") for i in range(50)]
    _, h1 = sc.split(s)
    _, h2 = sc.split(list(reversed(s)))
    assert {x.name for x in h1} == {x.name for x in h2}
    assert 5 <= len(h1) <= 25
    assert sc.is_hidden(scenario("s0", hidden=True))
    assert not sc.is_hidden(scenario("s0", hidden=False))


# scenario format -------------------------------------------------------------------
def test_sample_scenarios_load():
    data = sc.load(SAMPLE)
    assert data.auth and data.auth.header == "Authorization"
    assert len(data.scenarios) == 12


@pytest.mark.parametrize("bad", [
    {"scenarios": [{"name": "", "steps": [{"method": "GET", "path": "/"}]}]},
    {"scenarios": [{"name": "no steps", "steps": []}]},
    {"scenarios": [{"name": "bad method", "steps": [{"method": "FETCH", "path": "/"}]}]},
    {"scenarios": [{"name": "typo", "steps": [{"method": "GET", "path": "/", "expct": {}}]}]},
])
def test_bad_scenarios_are_rejected(bad):
    with pytest.raises(ValidationError):
        ScenarioFile.model_validate(bad)


def test_body_is_sent_only_when_given():
    with_body = Scenario.model_validate({"name": "a", "steps": [{"method": "POST", "path": "/", "json": None}]})
    without = scenario("b")
    assert with_body.steps[0].sends_body and not without.steps[0].sends_body
    # The pytest worker gets the same meaning back after serialisation.
    back = [Scenario.model_validate(x) for x in json.loads(sc.dump([with_body, without]))]
    assert back[0].steps[0].sends_body and not back[1].steps[0].sends_body


def test_subset_mismatch():
    assert sc._subset_mismatch({"a": 1}, {"a": 1, "b": 2}) is None
    assert "missing" in sc._subset_mismatch({"c": 1}, {"a": 1})
    assert "expected 1" in sc._subset_mismatch({"a": 1}, {"a": 2})


# running a scenario ----------------------------------------------------------------
def _client():
    store = {}

    def handler(req: httpx.Request):
        if req.method == "POST":
            store[1] = {"id": 1, **json.loads(req.content)}
            return httpx.Response(201, json=store[1])
        return httpx.Response(200, json=store.get(1, {}))
    return httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))


def test_run_scenario_saves_and_fills_values():
    s = Scenario.model_validate({"name": "round trip", "steps": [
        {"method": "POST", "path": "/todos", "json": {"title": "t"}, "expect": {"status": 201}, "save": {"id": "id"}},
        {"method": "GET", "path": "/todos/{id}", "expect": {"status": 200, "json_subset": {"id": 1, "title": "t"}}},
    ]})
    sc.run_scenario(_client(), s)


def test_run_scenario_reports_wrong_status():
    s = Scenario.model_validate({"name": "x", "steps": [
        {"method": "POST", "path": "/todos", "json": {"title": "t"}, "expect": {"status": 200}}]})
    with pytest.raises(AssertionError, match="step 1 .*expected status 200, got 201"):
        sc.run_scenario(_client(), s)


# results ---------------------------------------------------------------------------
def test_suite_result_counts():
    r = SuiteResult(suite="v", tests=[
        TestResult(id="a", kind="schema", outcome="passed"),
        TestResult(id="b", kind="scenario", outcome="failed"),
        TestResult(id="c", kind="scenario", outcome="error"),
        TestResult(id="d", kind="scenario", outcome="skipped")])
    assert (r.total, r.passed, r.failed, r.pass_rate) == (4, 1, 2, 0.25)
    assert [t.id for t in r.failures()] == ["b", "c"]
    assert json.loads(r.model_dump_json())["pass_rate"] == 0.25


def test_clean_message_drops_tracebacks():
    raw = ("FailureGroup\n+ Exception Group Traceback (most recent call last):\n"
           "  |   File \"x.py\", line 1, in f\n  | Schemathesis found 1 distinct failure\n"
           "  | - Server error\n  | curl -X GET http://api/todos/1\n  | more noise")
    cleaned = clean_message(raw)
    assert "Schemathesis found 1 distinct failure" in cleaned and "curl -X GET" in cleaned
    assert "File \"x.py\"" not in cleaned and "more noise" not in cleaned


def test_clean_message_keeps_nested_schemathesis_detail():
    """Found by a real run: nested groups lost everything but 'Hypothesis found 2 failures'."""
    raw = ("ExceptionGroup: Hypothesis found 2 distinct failures in explicit examples. (2 sub-exceptions)\n"
           "+-+---------------- 1 ----------------\n"
           "    | schemathesis.core.failures.FailureGroup: Schemathesis found 1 distinct failure\n"
           "    | - ST103 Undocumented status code\n"
           "    |     Received: 400\n"
           "    |     Documented: 201, 401, 422\n"
           "    | curl -X POST http://api/todos\n")
    cleaned = clean_message(raw)
    for needle in ("ST103 Undocumented status code", "Received: 400", "Documented: 201, 401, 422", "curl -X POST"):
        assert needle in cleaned


def test_saved_values_keep_their_type():
    """Found by a real run: a saved integer id was filled in as the string "12", so the test
    demanded a string id and a repair changed the API to match."""
    assert sc._fill("{id}", {"id": 12}) == 12
    assert sc._fill({"id": "{id}", "path": "/todos/{id}"}, {"id": 12}) == {"id": 12, "path": "/todos/12"}
    assert sc._fill("{missing}", {"id": 12}) == "{missing}"
    assert sc._fill(["{flag}"], {"flag": True}) == [True]
