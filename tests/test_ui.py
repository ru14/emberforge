"""`emberforge ui`: the page, the token guard, inputs, and the live event stream."""
import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from emberforge.ui import create_app

TOKEN = "page-token"
H = {"X-EmberForge-Token": TOKEN}


def fake_report(run_id="20261129-120000-abcdef"):
    return SimpleNamespace(status="verified", reasons=["All 3 visible tests passed."], run_id=run_id,
                           cost=SimpleNamespace(cost_usd=0.0123, calls=4), seconds=12.3)


@pytest.fixture
def ui(make_settings, tmp_path):
    seen = {}

    def builder(path, *, settings, sandbox, log, project):
        seen.update(path=path, data=path.read_bytes(), sandbox=sandbox, project=project)
        log("Spec: 2 endpoints")
        log("Round 0: visible 3/3 passed")
        return fake_report()
    settings = make_settings(home=tmp_path / "home")
    return TestClient(create_app(settings, builder=builder, token=TOKEN)), seen, settings


def wait_events(client, job):
    with client.stream("GET", f"/api/jobs/{job}/events", params={"t": TOKEN}) as r:
        assert r.status_code == 200
        text = "".join(r.iter_text())
    lines = [json.loads(b.split("data: ", 1)[1])["line"] for b in text.split("\n\n") if b.startswith("data: ")]
    done = json.loads(text.split("event: done\ndata: ", 1)[1].split("\n\n", 1)[0])
    return lines, done


def test_page_carries_its_token(ui):
    client, _, _ = ui
    page = client.get("/").text
    assert f'const TOKEN = "{TOKEN}"' in page and "__TOKEN__" not in page


def test_text_build_streams_lines_then_the_result(ui):
    client, seen, settings = ui
    r = client.post("/api/build", data={"text": "  # Todo API\n- add todos  "}, headers=H)
    assert r.status_code == 200
    lines, done = wait_events(client, r.json()["job"])
    assert lines == ["Spec: 2 endpoints", "Round 0: visible 3/3 passed"]
    assert done["status"] == "verified" and done["cost_usd"] == 0.0123 and done["run_id"] == "20261129-120000-abcdef"
    assert seen["data"] == b"# Todo API\n- add todos" and seen["path"].suffix == ".md"
    assert seen["path"].parent == settings.home / "ui-inputs" and seen["sandbox"] == "docker"


def test_recorded_audio_is_passed_on_as_a_file(ui):
    client, seen, _ = ui
    r = client.post("/api/build", files={"file": ("voice-note.wav", b"RIFF....WAVE", "audio/wav")}, headers=H)
    wait_events(client, r.json()["job"])
    assert seen["path"].suffix == ".wav" and seen["data"] == b"RIFF....WAVE"


@pytest.mark.parametrize("kwargs, code, needle", [
    ({"data": {"text": "   "}}, 422, "type the requirements"),
    ({"files": {"file": ("notes.exe", b"x", "application/octet-stream")}}, 422, "not supported"),
    ({"files": {"file": ("empty.png", b"", "image/png")}}, 422, "empty"),
])
def test_bad_input_is_refused(ui, kwargs, code, needle):
    client, seen, _ = ui
    r = client.post("/api/build", headers=H, **kwargs)
    assert r.status_code == code and needle in r.json()["detail"] and not seen


def test_another_website_cannot_start_a_build(ui):
    """The token is only in the served page, so a cross-site form post cannot spend money."""
    client, seen, _ = ui
    assert client.post("/api/build", data={"text": "x"}).status_code == 403
    assert client.post("/api/build", data={"text": "x"}, headers={"X-EmberForge-Token": "guess"}).status_code == 403
    assert client.get("/api/jobs/x/events").status_code == 403
    assert not seen


def test_one_build_at_a_time(make_settings, tmp_path):
    import threading
    release = threading.Event()

    def slow(path, **kw):
        release.wait(5)
        return fake_report()
    client = TestClient(create_app(make_settings(home=tmp_path / "home"), builder=slow, token=TOKEN))
    first = client.post("/api/build", data={"text": "a"}, headers=H)
    assert client.post("/api/build", data={"text": "b"}, headers=H).status_code == 409
    release.set()
    wait_events(client, first.json()["job"])
    for _ in range(50):  # the lock is released just after the result is published
        if client.post("/api/build", data={"text": "c"}, headers=H).status_code == 200:
            break
        time.sleep(0.02)
    else:
        pytest.fail("a second build never became possible")


def test_a_crashing_build_still_answers(make_settings, tmp_path):
    def boom(path, **kw):
        raise RuntimeError("docker is not running")
    client = TestClient(create_app(make_settings(home=tmp_path / "home"), builder=boom, token=TOKEN))
    lines, done = wait_events(client, client.post("/api/build", data={"text": "a"}, headers=H).json()["job"])
    assert done["status"] == "error" and "docker is not running" in lines[-1]


def test_report_is_served_only_for_real_run_ids(ui):
    client, _, settings = ui
    run = settings.home / "runs" / "20261129-120000-abcdef"
    run.mkdir(parents=True)
    (run / "report.html").write_text("<h1>report</h1>")
    assert client.get(f"/runs/{run.name}/report.html", params={"t": TOKEN}).text == "<h1>report</h1>"
    assert client.get(f"/runs/{run.name}/report.html").status_code == 403
    assert client.get("/runs/..%2F..%2Fetc/report.html", params={"t": TOKEN}).status_code == 404


# -- Studio views: history, files, API testing ------------------------------------------------
import httpx

from emberforge.store import Store

SPEC = """openapi: 3.1.0
info: {title: Books, version: '1'}
paths:
  /books:
    post:
      summary: Add a book
      requestBody: {content: {application/json: {schema: {type: object}}}}
      responses: {'201': {description: Created}}
  /books/{book_id}:
    get:
      responses: {'200': {description: OK}}
"""


def a_run(settings, status="verified"):
    store = Store(settings.home)
    run_id, rdir = store.new_run()
    store.tag_run(run_id, project="books", kind="build")
    (rdir / "requirements.md").write_text("# Books")
    (rdir / "spec.yaml").write_text(SPEC)
    (rdir / "final").mkdir()
    (rdir / "final" / "main.py").write_text("app = None\n")
    (rdir / "report.json").write_text(json.dumps({
        "status": status, "visible": {"passed": 9, "total": 9}, "hidden": {"passed": 4, "total": 4},
        "cost": {"cost_usd": 0.01234}, "repair_rounds_used": 1}))
    return run_id


class FakeBox:
    started = stopped = 0

    def __init__(self, app_dir):
        self.app_dir = app_dir

    def start(self):
        FakeBox.started += 1
        return "http://sandbox.test:5000"

    def stop(self):
        FakeBox.stopped += 1


@pytest.fixture
def studio(make_settings, tmp_path):
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(201, json={"id": 1, "title": "Dune"})
    settings = make_settings(home=tmp_path / "home")
    FakeBox.started = FakeBox.stopped = 0
    app = create_app(settings, builder=lambda *a, **k: fake_report(), token=TOKEN, sandbox_factory=FakeBox,
                     http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    return TestClient(app), settings, sent


def test_history_and_run_files(studio):
    client, settings, _ = studio
    run_id = a_run(settings)
    rows = client.get("/api/runs", headers=H).json()
    assert rows[0]["id"] == run_id and rows[0]["visible"] == [9, 9] and rows[0]["cost_usd"] == 0.0123
    assert rows[0]["has_code"] is True
    files = client.get(f"/api/runs/{run_id}", headers=H).json()
    assert files["code"] == "app = None\n" and files["requirements"] == "# Books"
    assert files["routes"] == [
        {"method": "POST", "path": "/books", "summary": "Add a book", "has_body": True},
        {"method": "GET", "path": "/books/{book_id}", "summary": "", "has_body": False}]
    assert client.get("/api/runs", ).status_code == 403
    assert client.get("/api/runs/20991231-000000-abcdef", headers=H).status_code == 404


def test_try_sends_requests_only_to_the_sandboxed_app(studio):
    client, settings, sent = studio
    run_id = a_run(settings)
    assert client.post("/api/try", json={"method": "GET", "path": "/books"}, headers=H).status_code == 409
    assert client.post(f"/api/runs/{run_id}/serve", headers=H).json()["run_id"] == run_id
    assert client.get("/api/serve", headers=H).json() == {"run_id": run_id}
    r = client.post("/api/try", headers=H, json={"method": "post", "path": "/books",
                                                  "headers": {"Authorization": "Bearer test-token-alice"},
                                                  "body": '{"title": "Dune"}'}).json()
    assert r["status"] == 201 and json.loads(r["body"]) == {"id": 1, "title": "Dune"}
    req = sent[0]
    assert str(req.url) == "http://sandbox.test:5000/books" and req.method == "POST"
    assert req.headers["authorization"] == "Bearer test-token-alice" and req.content == b'{"title": "Dune"}'
    for bad in ("http://evil.test/x", "//evil.test/x", "books", "/x\\..\\y"):
        assert client.post("/api/try", headers=H, json={"method": "GET", "path": bad}).status_code == 422, bad
    assert client.post("/api/try", headers=H, json={"method": "TRACE", "path": "/"}).status_code == 422
    assert len(sent) == 1
    client.post("/api/serve/stop", headers=H)
    assert FakeBox.stopped == 1 and client.get("/api/serve", headers=H).json() == {"run_id": None}


def test_starting_another_api_stops_the_first(studio):
    client, settings, _ = studio
    first, second = a_run(settings), a_run(settings)
    client.post(f"/api/runs/{first}/serve", headers=H)
    client.post(f"/api/runs/{second}/serve", headers=H)
    assert FakeBox.started == 2 and FakeBox.stopped == 1


def test_team_report_is_written_on_open(studio):
    client, settings, _ = studio
    r = client.get("/team-report.html", params={"t": TOKEN})
    assert r.status_code == 200 and "<html" in r.text.lower() and (settings.home / "team-report.html").exists()
    assert client.get("/team-report.html").status_code == 403
