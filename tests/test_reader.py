import base64
import json

import httpx
import pytest

from emberforge import reader
from emberforge.exceptions import ContractViolation
from emberforge.gateway import Gateway
from emberforge.store import Store

PNG = base64.b64decode(  # a 1x1 PNG
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def recording_gateway(make_settings, tmp_path, reply: str):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}],
                                         "usage": {"prompt_tokens": 1500, "completion_tokens": 300}})
    store = Store(tmp_path / "home")
    return Gateway(make_settings(), store, client=httpx.Client(transport=httpx.MockTransport(handler))), sent, store


def test_attachment_parts(tmp_path):
    (tmp_path / "board.PNG").write_bytes(PNG)
    (tmp_path / "spec.pdf").write_bytes(b"%PDF-1.4 tiny")
    img, pdf = reader.attachment(tmp_path / "board.PNG"), reader.attachment(tmp_path / "spec.pdf")
    assert img.part["type"] == "image_url" and img.part["image_url"]["url"].startswith("data:image/png;base64,")
    assert pdf.part == {"type": "file", "file": {"filename": "spec.pdf (13 bytes)",
                                                  "file_data": "data:application/pdf;base64,"
                                                  + base64.b64encode(b"%PDF-1.4 tiny").decode()}}
    assert img.tokens_estimate == reader.IMAGE_TOKENS and pdf.tokens_estimate >= reader.IMAGE_TOKENS
    assert reader.is_document(tmp_path / "x.jpeg") and not reader.is_document(tmp_path / "x.md")


@pytest.mark.parametrize("name, data, needle", [
    ("notes.txt", b"hello", "not an image, PDF or audio file"),
    ("empty.png", b"", "is empty"),
])
def test_bad_files_are_refused(tmp_path, name, data, needle):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(ValueError, match=needle):
        reader.attachment(tmp_path / name)


def test_oversized_files_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "MAX_BYTES", 10)
    (tmp_path / "big.png").write_bytes(PNG)
    with pytest.raises(ValueError, match="the limit is"):
        reader.attachment(tmp_path / "big.png")


def test_image_goes_to_the_api_but_not_into_the_trace(make_settings, tmp_path):
    (tmp_path / "whiteboard.png").write_bytes(PNG)
    gw, sent, store = recording_gateway(make_settings, tmp_path, "# Todo API\n\n- Users create todos with a title.")
    run_id, run_dir = store.new_run()
    reqs = reader.read_requirements(gw, run_id=run_id, path=tmp_path / "whiteboard.png")
    assert reqs.text.startswith("# Todo API") and reqs.source.endswith("whiteboard.png")
    content = sent[0]["messages"][1]["content"]
    assert content[0]["type"] == "text" and content[1]["type"] == "image_url"
    assert "response_format" not in sent[0]  # plain text answer, not JSON mode
    trace_text = (run_dir / "trace.jsonl").read_text()
    entry = json.loads(trace_text)
    assert entry["stage"] == "read" and entry["attachments"] == [f"whiteboard.png ({len(PNG)} bytes)"]
    assert base64.b64encode(PNG).decode() not in trace_text


@pytest.mark.parametrize("reply, needle", [
    ("NO REQUIREMENTS FOUND", "No API requirements were found"),
    ("too short", "Only 9 characters"),
])
def test_nothing_readable_is_reported(make_settings, tmp_path, reply, needle):
    (tmp_path / "cat.jpg").write_bytes(PNG)
    gw, _, _ = recording_gateway(make_settings, tmp_path, reply)
    with pytest.raises(ContractViolation, match=needle):
        reader.read_requirements(gw, run_id=None, path=tmp_path / "cat.jpg")


def test_budget_guard_counts_the_image(make_settings, tmp_path):
    from emberforge.exceptions import BudgetExceeded
    (tmp_path / "w.png").write_bytes(PNG)
    s = make_settings(budget_usd=0.002, price_in_per_mtok=1.0, price_out_per_mtok=0.0)  # text alone is affordable
    gw = Gateway(s, Store(tmp_path / "home"), client=httpx.Client(transport=httpx.MockTransport(
        lambda r: pytest.fail("must not be sent"))))
    with pytest.raises(BudgetExceeded):
        reader.read_requirements(gw, run_id=None, path=tmp_path / "w.png")


def test_build_reads_an_image_first(tmp_path, monkeypatch):
    """`emberforge build board.png`: the read step, then the usual pipeline from its text."""
    from emberforge.build import build
    from emberforge.config import Settings
    from test_build import ROOT, stand_in_answers
    answers = stand_in_answers(tmp_path)
    todo = (ROOT / "examples" / "requirements" / "todo.md").read_text()

    def fake_chat(self, **kw):
        assert kw["stage"] == "read" and kw["attachments"]
        return todo
    def fake_json(self, **kw):
        return answers[kw["stage"].rsplit("-", 1)[0].split(".", 1)[0]]
    monkeypatch.setattr(Gateway, "chat", fake_chat)
    monkeypatch.setattr(Gateway, "chat_json", fake_json)
    monkeypatch.setattr(Gateway, "chat_yaml", fake_json)
    (tmp_path / "board.png").write_bytes(PNG)
    s = Settings(api_base="x", api_key="x", model="x", price_in_per_mtok=1, price_out_per_mtok=1,
                 budget_usd=10, home=tmp_path / "home")
    report = build(tmp_path / "board.png", settings=s, sandbox="local", max_rounds=2, max_examples=5, log=lambda m: None)
    run_dir = tmp_path / "home" / "runs" / report.run_id
    assert report.status == "verified", report.reasons
    assert (run_dir / "requirements-source.png").read_bytes() == PNG
    assert (run_dir / "requirements.md").read_text().strip() == todo.strip()


def test_build_stops_cleanly_when_nothing_is_readable(tmp_path, monkeypatch):
    from emberforge.build import build
    from emberforge.config import Settings
    monkeypatch.setattr(Gateway, "chat", lambda self, **kw: "NO REQUIREMENTS FOUND")
    (tmp_path / "cat.png").write_bytes(PNG)
    s = Settings(api_base="x", api_key="x", model="x", price_in_per_mtok=1, price_out_per_mtok=1,
                 budget_usd=10, home=tmp_path / "home")
    report = build(tmp_path / "cat.png", settings=s, sandbox="local", log=lambda m: None)
    assert report.status == "failing" and report.failed_stage == "read"


def test_audio_is_sent_as_input_audio(tmp_path, make_settings):
    """Audio uses Chat Completions' documented input_audio part: base64 data plus a format."""
    (tmp_path / "note.wav").write_bytes(b"RIFF....WAVEfmt fake audio")
    att = reader.attachment(tmp_path / "note.wav")
    assert att.is_audio and att.mime == "audio/wav"
    assert att.part == {"type": "input_audio", "input_audio": {
        "data": base64.b64encode(b"RIFF....WAVEfmt fake audio").decode(), "format": "wav"}}
    assert reader.is_document(tmp_path / "x.mp3") and not reader.is_document(tmp_path / "x.mp4")
    gw, sent, _ = recording_gateway(make_settings, tmp_path, "# Library API\n\n- Members add books with a title.")
    reader.read_requirements(gw, run_id=None, path=tmp_path / "note.wav")
    content = sent[0]["messages"][1]["content"]
    assert content[1]["type"] == "input_audio" and "audio recording" in content[0]["text"]


def test_video_is_not_accepted_yet(tmp_path):
    (tmp_path / "meeting.mp4").write_bytes(b"x")
    with pytest.raises(ValueError, match="not an image, PDF or audio file"):
        reader.attachment(tmp_path / "meeting.mp4")
