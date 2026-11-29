import json

import httpx
import pytest

from emberforge import trace
from emberforge.cli import main
from emberforge.gateway import Gateway
from emberforge.store import Store


def client(content='{"ok": true}'):
    def handler(request):
        return httpx.Response(200, json={
            "id": "resp-123", "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 500,
                      "prompt_tokens_details": {"cached_tokens": 400},
                      "completion_tokens_details": {"reasoning_tokens": 300}}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_every_call_is_traced_in_its_run(make_settings, tmp_path):
    store = Store(tmp_path)
    run_id, run_dir = store.new_run()
    gw = Gateway(make_settings(), store, client=client())
    gw.chat_json(run_id=run_id, stage="spec-1", system="SYSTEM PROMPT", user="the requirements")
    entry = json.loads((run_dir / "trace.jsonl").read_text())
    assert entry["run_id"] == run_id and entry["stage"] == "spec-1" and entry["response_id"] == "resp-123"
    assert entry["system"] == "SYSTEM PROMPT" and entry["user"] == "the requirements"
    assert entry["response"] == '{"ok": true}'
    assert (entry["input_tokens"], entry["cached_tokens"], entry["output_tokens"], entry["reasoning_tokens"]) \
        == (1000, 400, 500, 300)
    assert entry["cost_usd"] == pytest.approx(store.run_cost(run_id)["cost_usd"])


def test_calls_outside_a_run_go_to_the_shared_file(make_settings, tmp_path):
    store = Store(tmp_path)
    Gateway(make_settings(), store, client=client()).chat(run_id=None, stage="ping", system="s", user="u")
    assert (tmp_path / trace.UNASSIGNED).exists()


def test_export_totals_match_the_ledger(make_settings, tmp_path):
    store = Store(tmp_path / "home")
    run_id, _ = store.new_run()
    gw = Gateway(make_settings(), store, client=client())
    for stage in ("spec-1", "spec-2", "code-1"):
        gw.chat(run_id=run_id, stage=stage, system="s", user="secret requirements")
    store.record_call(None, "old-call", 10, 20, 0.001)  # made before tracing existed

    jsonl, summary = trace.export(store, tmp_path / "out")
    lines = [json.loads(l) for l in jsonl.read_text().splitlines()]
    assert len(lines) == 3 and all("secret requirements" in l["user"] for l in lines)
    text = summary.read_text()
    assert "| spec | 2 |" in text and "| code | 1 |" in text and "**4**" in text
    assert f"**${store.total_spent():.4f}**" in text
    assert "1 early call(s) were made before full tracing existed" in text

    jsonl, _ = trace.export(store, tmp_path / "out2", include_content=False)
    assert "secret requirements" not in jsonl.read_text()
    assert json.loads(jsonl.read_text().splitlines()[0])["output_tokens"] == 500


def test_trace_command(make_settings, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EMBERFORGE_HOME", str(tmp_path / "home"))
    store = Store(tmp_path / "home")
    Gateway(make_settings(home=tmp_path / "home"), store, client=client()).chat(
        run_id=None, stage="ping", system="s", user="u")
    assert main(["trace", "--out", str(tmp_path / "export"), "--no-content"]) == 0
    assert "EmberForge model usage trace" in capsys.readouterr().out
    assert (tmp_path / "export" / "trace-summary.md").exists()
