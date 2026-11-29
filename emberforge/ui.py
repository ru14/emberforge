"""`emberforge studio`: EmberForge Studio, a local web workspace over the existing pipeline.

- New build: type, speak (the browser records the microphone as WAV) or upload an image, PDF or
  audio file, then run the same `build` as the command line and watch its real log, live.
- Generated code, Quality report: the files of any run (main.py, the contract, report.html).
- API testing: start a run's API in the same locked-down sandbox and send requests to it from the
  page, so no Postman is needed. Only that one sandboxed app can be reached, never another host.
- Team insights: team-report.html, regenerated on open. Build history: every build and check.

Safety: the server listens on 127.0.0.1 only and runs one build at a time. Every request except
the page itself must carry a token that exists only in the page it serves, so another website
open in the browser cannot start builds (and spend money) or read results through it.
"""
from __future__ import annotations

import contextlib
import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

import yaml
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from .config import Settings
from .reader import AUDIO_TYPES, IMAGE_TYPES, MAX_BYTES, PDF
from .store import Store

RUN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
ALLOWED = {".md", ".txt", PDF, *IMAGE_TYPES, *AUDIO_TYPES}
PAGE = Path(__file__).parent / "templates" / "ui" / "index.html"
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
SERVE_MINUTES = 30
Builder = Callable[..., object]  # build(path, settings=..., log=...) -> Report
SandboxFactory = Callable[[Path], object]  # app_dir -> object with start() -> base URL, stop()


class Job:
    def __init__(self, job_id: str):
        self.id = job_id
        self.lines: list[str] = []
        self.result: dict | None = None
        self.cond = threading.Condition()

    def log(self, line: str) -> None:
        with self.cond:
            self.lines.append(str(line))
            self.cond.notify_all()

    def finish(self, result: dict) -> None:
        with self.cond:
            self.result = result
            self.cond.notify_all()


class TryRequest(BaseModel):
    method: str
    path: str
    headers: dict[str, str] = {}
    body: str = ""


def _run(job: Job, builder: Builder, path: Path, settings: Settings, sandbox: str) -> None:
    try:
        report = builder(path, settings=settings, sandbox=sandbox, log=job.log, project="studio")
        job.finish({"status": report.status, "reasons": report.reasons, "run_id": report.run_id,
                    "cost_usd": round(report.cost.cost_usd, 4), "calls": report.cost.calls,
                    "seconds": round(report.seconds)})
    except Exception as exc:  # the page must always get an answer
        job.log(f"Error: {type(exc).__name__}: {exc}")
        job.finish({"status": "error", "reasons": [str(exc)], "run_id": None})


def _summary(run_dir: Path) -> dict:
    try:
        r = json.loads((run_dir / "report.json").read_text())
    except (OSError, ValueError):
        return {}
    return {"visible": [r["visible"]["passed"], r["visible"]["total"]],
            "hidden": [r["hidden"]["passed"], r["hidden"]["total"]],
            "cost_usd": round(r["cost"]["cost_usd"], 4), "repairs": r.get("repair_rounds_used", 0),
            "status": r.get("status")}


def _routes(spec_text: str) -> list[dict]:
    try:
        spec = yaml.safe_load(spec_text) or {}
    except yaml.YAMLError:
        return []
    out = []
    for path, ops in (spec.get("paths") or {}).items():
        for method, op in (ops or {}).items():
            if method.upper() in METHODS and isinstance(op, dict):
                body = ((op.get("requestBody") or {}).get("content") or {}).get("application/json")
                out.append({"method": method.upper(), "path": path, "summary": op.get("summary", ""),
                            "has_body": body is not None})
    return out


def create_app(settings: Settings, *, builder: Builder | None = None, sandbox: str = "docker",
               token: str | None = None, sandbox_factory: SandboxFactory | None = None,
               http_client=None) -> FastAPI:
    if builder is None:
        from .build import build as builder
    if sandbox_factory is None:
        from .orchestrator import make_sandbox
        sandbox_factory = lambda app_dir: make_sandbox(sandbox, app_dir)
    if http_client is None:
        import httpx
        http_client = httpx.Client(timeout=30, follow_redirects=False)
    token = token or secrets.token_urlsafe(24)
    store = Store(settings.home)
    inputs = settings.home / "ui-inputs"
    jobs: dict[str, Job] = {}
    busy = threading.Lock()
    live = {"box": None, "base": None, "run_id": None, "timer": None}
    live_lock = threading.Lock()
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        yield
        stop_live()  # never leave a sandboxed API running after the studio stops

    app = FastAPI(title="EmberForge Studio", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.token = token

    def check(request: Request) -> None:
        given = request.headers.get("x-emberforge-token") or request.query_params.get("t")
        if not given or not secrets.compare_digest(given, token):
            raise HTTPException(403, "missing or wrong page token; reload the page")

    def run_dir(run_id: str) -> Path:
        path = store.runs_dir / run_id
        if not RUN_ID.fullmatch(run_id) or not path.is_dir():
            raise HTTPException(404, "no such run")
        return path

    def app_dir(rdir: Path) -> Path | None:
        for name in ("final", "app"):
            if (rdir / name / "main.py").is_file():
                return rdir / name
        return None

    def stop_live() -> None:
        with live_lock:
            box, timer = live["box"], live["timer"]
            live.update(box=None, base=None, run_id=None, timer=None)
        if timer:
            timer.cancel()
        if box:
            box.stop()

    @app.get("/", response_class=HTMLResponse)
    def page():
        return PAGE.read_text().replace("__TOKEN__", token)

    # -- builds -----------------------------------------------------------------------------
    @app.post("/api/build")
    async def start(request: Request, text: str = Form(""), file: UploadFile | None = File(None)):
        check(request)
        if file is not None and file.filename:
            suffix = Path(file.filename).suffix.lower()
            if suffix not in ALLOWED:
                raise HTTPException(422, f"{suffix or 'that file'} is not supported: use text, an image, a PDF, "
                                         ".wav or .mp3")
            data = await file.read(MAX_BYTES + 1)
            if not data:
                raise HTTPException(422, "the file is empty")
            if len(data) > MAX_BYTES:
                raise HTTPException(413, f"the file is over {MAX_BYTES // 1_000_000} MB")
        elif text.strip():
            suffix, data = ".md", text.strip().encode()
        else:
            raise HTTPException(422, "type the requirements, record them, or attach a file")
        if not busy.acquire(blocking=False):
            raise HTTPException(409, "a build is already running; wait for it to finish")
        job = Job(time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3))
        inputs.mkdir(parents=True, exist_ok=True)
        path = inputs / f"requirements-{job.id}{suffix}"
        path.write_bytes(data)
        jobs[job.id] = job

        def work():
            try:
                _run(job, builder, path, settings, sandbox)
            finally:
                busy.release()
        threading.Thread(target=work, daemon=True).start()
        return {"job": job.id}

    @app.get("/api/jobs/{job_id}/events")
    def events(job_id: str, request: Request):
        check(request)
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such build")

        def stream():
            sent = 0
            while True:
                with job.cond:
                    if sent == len(job.lines) and job.result is None:
                        job.cond.wait(timeout=15)
                    new, done = job.lines[sent:], job.result
                for line in new:
                    yield f"data: {json.dumps({'line': line})}\n\n"
                sent += len(new)
                if done is not None and sent == len(job.lines):
                    yield f"event: done\ndata: {json.dumps(done)}\n\n"
                    return
                if not new:
                    yield ": keep-alive\n\n"
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    # -- history, files and reports -----------------------------------------------------------
    @app.get("/api/runs")
    def runs(request: Request):
        check(request)
        rows = []
        for run in reversed(store.list_runs()):
            kind = run["kind"] or "build"
            if kind.startswith(("bench", "scale")):
                continue
            rdir = store.runs_dir / run["id"]
            rows.append({"id": run["id"], "created_at": run["created_at"], "kind": kind,
                         "project": run["project"] or "", "author": run["author"] or "",
                         "status": run["status"], **_summary(rdir),
                         "has_code": app_dir(rdir) is not None})
            if len(rows) == 100:
                break
        return rows

    @app.get("/api/runs/{run_id}")
    def run_files(run_id: str, request: Request):
        check(request)
        rdir = run_dir(run_id)
        code_dir = app_dir(rdir)
        read = lambda p: p.read_text(errors="replace") if p.is_file() else ""
        spec = read(rdir / "spec.yaml")
        return {"id": run_id, "requirements": read(rdir / "requirements.md"),
                "code": read(code_dir / "main.py") if code_dir else "", "spec": spec,
                "routes": _routes(spec), "summary": _summary(rdir),
                "has_report": (rdir / "report.html").is_file()}

    @app.get("/runs/{run_id}/report.html")
    def report(run_id: str, request: Request):
        check(request)
        path = run_dir(run_id) / "report.html"
        if not path.is_file():
            raise HTTPException(404, "this run has no report")
        return FileResponse(path, media_type="text/html")

    @app.get("/team-report.html")
    def team(request: Request):
        check(request)
        from .reporting.team_report import write
        return FileResponse(write(store), media_type="text/html")

    # -- API testing in the sandbox -------------------------------------------------------------
    @app.post("/api/runs/{run_id}/serve")
    def serve(run_id: str, request: Request):
        check(request)
        code_dir = app_dir(run_dir(run_id))
        if code_dir is None:
            raise HTTPException(422, "this run has no code to start")
        stop_live()
        box = sandbox_factory(code_dir)
        try:
            base = box.start()
        except Exception as exc:
            try:
                box.stop()
            finally:
                raise HTTPException(502, f"the API did not start: {exc}") from None
        timer = threading.Timer(SERVE_MINUTES * 60, stop_live)
        timer.daemon = True
        with live_lock:
            live.update(box=box, base=base.rstrip("/"), run_id=run_id, timer=timer)
        timer.start()
        return {"run_id": run_id, "minutes": SERVE_MINUTES}

    @app.post("/api/serve/stop")
    def serve_stop(request: Request):
        check(request)
        stop_live()
        return {"stopped": True}

    @app.get("/api/serve")
    def serve_status(request: Request):
        check(request)
        return {"run_id": live["run_id"]}

    @app.post("/api/try")
    def try_request(req: TryRequest, request: Request):
        check(request)
        base = live["base"]
        if not base:
            raise HTTPException(409, "start an API first")
        method = req.method.upper()
        if method not in METHODS:
            raise HTTPException(422, f"method must be one of {', '.join(sorted(METHODS))}")
        # Only a path on the one sandboxed app: no scheme, host or "//" that could reach elsewhere.
        if not req.path.startswith("/") or req.path.startswith("//") or "://" in req.path or "\\" in req.path:
            raise HTTPException(422, "the path must start with / , for example /books")
        headers = {k: v for k, v in req.headers.items() if k.strip() and k.lower() not in {"host", "content-length"}}
        content = req.body.encode() if req.body.strip() and method in {"POST", "PUT", "PATCH", "DELETE"} else None
        if content is not None:
            headers.setdefault("Content-Type", "application/json")
        started = time.perf_counter()
        try:
            r = http_client.request(method, base + req.path, headers=headers, content=content)
        except Exception as exc:
            raise HTTPException(502, f"no answer from the API: {exc}") from None
        return {"status": r.status_code, "ms": round((time.perf_counter() - started) * 1000),
                "headers": {k: v for k, v in r.headers.items() if k.lower() in {"content-type", "location"}},
                "body": r.text[:200_000]}

    return app


def serve_ui(settings: Settings, *, port: int = 8765, sandbox: str = "docker", open_browser: bool = True) -> None:
    import uvicorn
    app = create_app(settings, sandbox=sandbox)
    url = f"http://127.0.0.1:{port}/"
    print(f"EmberForge Studio at {url}  (Ctrl-C to stop)", flush=True)
    if open_browser:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
