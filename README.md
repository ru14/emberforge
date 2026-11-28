# emberforge

An autonomous AI-powered API engineering agent using Meta Muse Ember. Transforms natural language requirements into backend code, executes API tests, detects bugs, repairs failures, and delivers verified APIs with transparent quality reports and budget-controlled execution.

## How it works

```
Start API in sandbox -> discover endpoints (OpenAPI) -> run visible tests
   fail -> RepairForge patches app code (max 3 rounds) -> re-run all visible tests
   pass -> hidden validation (tests the repair never saw) -> report
```

| Module | Role |
|---|---|
| `emberforge/specforge.py` | Requirements to OpenAPI spec and numbered acceptance criteria (one model call, one retry) |
| `emberforge/validation/contract_validator.py` | Checks a spec without the model: valid OpenAPI, declared error responses, defined security, criteria linked to real endpoints |
| `emberforge/prompts/` | Model instructions, one file per stage |
| `emberforge/orchestrator.py` | Runs the test, repair and validate loop for one project |
| `emberforge/testforge/` | Endpoint discovery, Schemathesis spec tests, scenario tests, results |
| `emberforge/repairforge.py` | Asks the model for a fix and applies it |
| `emberforge/validation/patch_validator.py` | Decides what a fix may touch: `.py` app files only, never tests or infrastructure |
| `emberforge/reporting/report_generator.py` | Writes `report.json` and `report.md` for each run |
| `emberforge/schemas.py` | Typed data passed between stages (scenarios, results, patches, reports) |
| `emberforge/exceptions.py` | Every error the pipeline raises on purpose |
| `emberforge/gateway.py` | The only path to the model; budget guard and cost ledger |
| `emberforge/sandbox.py` | Docker sandbox (default) or local process (trusted code only) |
| `emberforge/store.py` | SQLite run store and model-call ledger |

CodeForge (spec to code) and the scenario generator are not built yet, and SpecForge is not yet wired into a full run.

## Two kinds of tests

- **Spec tests** come from the API's OpenAPI document via Schemathesis: invalid and boundary inputs, response schemas, status codes, server errors. No model calls.
- **Scenario tests** (`scenarios.json`) check business logic, authentication and permissions across several requests. About 30% are held back as a hidden set, split by a stable hash of the scenario name. RepairForge never sees them; they run once at the end.

A run is `verified` only when both visible and hidden tests pass.

## Quick start

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv -e .
cp .env.example .env   # then fill in the Muse Ember settings
.venv/bin/python -m emberforge test examples/todo_api
```

The sample in `examples/todo_api` has two deliberate bugs, so the first run fails. Without model settings, the run stops before repairing and still writes a report to `.emberforge/runs/<run id>/report.md`.

Turn requirements into a spec (one model call, plus one retry if the spec fails the checks):

```bash
.venv/bin/python -m emberforge spec examples/requirements/todo.md
```

This writes `spec.yaml`, `criteria.json` and `spec-check.json` to a new run folder.

Check spending at any time:

```bash
.venv/bin/python -m emberforge budget
```

## Sandbox

Generated code runs in Docker by default (Docker Desktop or OrbStack; EmberForge also looks in `~/.orbstack/bin`), with no extra privileges, a read-only file system, memory, CPU and process limits, a non-root user, and a port bound to 127.0.0.1 only. The container can still reach the internet; blocking that needs the test runner inside the same isolated Docker network, which is not built yet.

Without Docker you can run code you trust (such as the sample) as a local process:

```bash
.venv/bin/python -m emberforge test examples/todo_api --sandbox local --unsafe-local
```

Do not use local mode for model-generated code.

## Budget

Every model call goes through `Gateway`, which refuses a call if its worst case (prompt plus maximum output) could take total spending past `EMBERFORGE_BUDGET_USD`, and logs actual token use to SQLite. If prices are not set in `.env`, it assumes high prices so the cap is never overrun.

The Muse Ember endpoint is assumed to be OpenAI-compatible (`POST {EMBER_API_BASE}/chat/completions`). If the hackathon API differs, change `Gateway._post`.

## Tests

```bash
.venv/bin/python -m pytest -q
```

Unit tests are split by area: `test_budget.py`, `test_sandbox.py`, `test_repairforge.py` and `test_runner.py`. `tests/test_loop.py` runs the whole loop on the sample with a stand-in model that returns a fix, and checks the run ends `verified`, the repair prompt never contained hidden tests, and the original sample was not modified.
