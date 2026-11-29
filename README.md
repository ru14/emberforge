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
| `emberforge/validation/contract_validator.py` | Checks a spec without the model (valid OpenAPI, declared error responses, defined security, criteria linked to real endpoints), and checks the running app against the locked spec every round |
| `emberforge/prompts/` | Model instructions, one file per stage |
| `emberforge/reader.py` | Requirements from an image or PDF, read by Muse Ember into Markdown |
| `emberforge/build.py` | `emberforge build`: requirements to verified API in one run |
| `emberforge/trace.py` | Prompt and token trace of every billed call, and its export |
| `emberforge/orchestrator.py` | Runs the test, repair and validate loop for one project |
| `emberforge/quality/mutation.py` | Mutation testing of a verified build against its locked scenarios |
| `emberforge/quality/` | Measured quality evidence: code quality before and after repair (Ruff, Bandit, Radon), test coverage per endpoint, requirements review |
| `emberforge/reporting/html_report.py` | Self-contained `report.html` per run (no scripts, no server) |
| `emberforge/testforge/regression.py` | Compares rounds test by test; a repair that breaks anything that passed is rolled back from a snapshot |
| `emberforge/validation/quality_gate.py` | The only place a run's status is decided, with the reasons in plain sentences |
| `emberforge/testforge/` | Endpoint discovery, Schemathesis spec tests, scenario tests, results |
| `emberforge/testforge/scenariogen.py` | Writes scenarios from the contract before any code exists, splits them visible/hidden, and locks them |
| `emberforge/codeforge.py` | Locked spec to `main.py`; the Dockerfile and package list come from a fixed template, never the model |
| `emberforge/validation/code_validator.py` | Static checks on all model-written code (first draft and every repair) before it runs: allowed imports only, no file/process/network access or dynamic code |
| `emberforge/repairforge.py` | Asks the model for a fix and applies it |
| `emberforge/validation/patch_validator.py` | Decides what a fix may touch: `.py` app files only, never tests or infrastructure |
| `emberforge/reporting/report_generator.py` | Writes `report.json` and `report.md` for each run |
| `emberforge/schemas.py` | Typed data passed between stages (scenarios, results, patches, reports) |
| `emberforge/exceptions.py` | Every error the pipeline raises on purpose |
| `emberforge/gateway.py` | The only path to the model; budget guard and cost ledger |
| `emberforge/sandbox.py` | Docker sandbox (default) or local process (trusted code only) |
| `emberforge/cleanup.py` | Finds and removes Docker resources left by runs that died mid-way |
| `emberforge/store.py` | SQLite run store and model-call ledger |


## Quality evidence

Every run's report also shows measured facts, never model-assigned scores, and says "not measured" where something was not:

- **Code quality, first draft vs reported code:** lint issues (Ruff), security findings (Bandit, with medium and high findings always listed in full), worst and average function complexity and maintainability index (Radon). The code is only parsed for this, never run.
- **Test coverage per endpoint:** for each endpoint, whether the scenarios test a success case, a missing login (401), another user's data (403), an unknown id (404), invalid input (422) and a boundary value, judged only where the spec makes that applicable, with any gaps listed.
- **Requirements review:** what SpecForge had to assume, and what the requirements leave open for a person to decide. It comes from the same SpecForge call, at no extra cost.

Each run writes `report.md` and a self-contained `report.html`.

**Mutation testing** checks whether the tests would catch real bugs: `emberforge mutate <run id>` makes small changes to a verified build's code, one at a time (remove a check, flip a comparison, loosen a limit by one, swap + and -, return an empty list, change an error code), runs each in the sandbox against every locked scenario, and reports which were caught. A survivor is either a gap in the tests or an equivalent change that other code already covers; the report shows each survivor's one-line diff for review. No model calls. On the verified inventory build, the tests caught 9 of 12 mutants; of the 3 survivors, one was equivalent and two were real gaps (no test sends a negative `max_price`, or an id past the 32-bit limit).

## Two kinds of tests

- **Spec tests** come from the API's OpenAPI document via Schemathesis: invalid and boundary inputs, response schemas, status codes, server errors. No model calls.
- **Scenario tests** (`scenarios.json`) check business logic, authentication and permissions across several requests. About 30% are held back as a hidden set, split by a stable hash of the scenario name. RepairForge never sees them; they run once at the end.

If the project has a locked `spec.yaml`, every round also runs **contract tests**: the running app's OpenAPI document is compared with the locked spec (endpoints, authentication, status codes, field names and types), so a repair cannot quietly change the API to suit a test.

Every round's code is snapshotted. A repair is kept only if it breaks nothing that passed before and leaves at least as many tests passing; otherwise it is **rolled back** and the next repair is told exactly what the rejected attempt broke. The run reports its best round, not its last.

The **quality gate** decides the status: `verified` needs every visible test (spec, scenario, contract) and every hidden test to pass, with hidden tests present and the locked scenarios unchanged; `visible-only` means the hidden tests failed or did not exist; anything else is `failing`. The report says why.

## Quick start

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv -e .
cp .env.example .env   # then add your Meta Model API key
.venv/bin/python -m emberforge build examples/requirements/todo.md
```

`build` takes plain-English requirements to a verified API in one run: SpecForge writes the contract, the scenario generator writes and locks the tests, CodeForge writes the app, and the test loop runs it in the Docker sandbox, repairs it (rolling back any repair that breaks something), runs the hidden tests, and lets the quality gate decide. The reported code is copied to the run's `final/` folder, and `report.md` shows every round, the reasons for the status and the cost of each stage.

A real run on `examples/requirements/todo.md` (Muse Ember, Docker): 30 acceptance criteria, 42 visible and 18 hidden scenarios, first draft 6/53 visible tests passing, 53/53 after two repairs with nothing broken, 18/18 hidden, verified in 87 seconds for $0.0115.

Requirements can also be a photo (whiteboard, sketch, screenshot) or a PDF: `emberforge build board.jpg`. Muse Ember reads it natively and writes it out as Markdown first, saved as the run's `requirements.md` for review, marking anything unreadable instead of guessing; the rest of the pipeline is unchanged. Preview just that step with `emberforge read board.jpg`.

The stages can also be run one at a time (`spec`, `scenarios`, `code`), and `test` runs the loop on a hand-written project such as `examples/todo_api`.

The sample in `examples/todo_api` has two deliberate bugs, so the first run fails. Without model settings, the run stops before repairing and still writes a report to `.emberforge/runs/<run id>/report.md`.

Turn requirements into a spec (one model call, plus one retry if the spec fails the checks):

```bash
.venv/bin/python -m emberforge spec examples/requirements/todo.md
```

This writes `spec.yaml`, `criteria.json` and `spec-check.json` to a new run folder. Then write and lock the acceptance scenarios for that run (one model call, plus one retry):

```bash
.venv/bin/python -m emberforge scenarios <run id>
```

The generator sees only the spec and criteria, never code. Its output is checked (every criterion covered, every step on a real endpoint, variables saved before use), split so each test category appears in both the visible and hidden sets, written read-only as `scenarios.visible.json` and `scenarios.hidden.json`, and fingerprinted in the run store. Hidden validation refuses to run if either file has changed.

Then write the app for that run (one model call, plus one retry if the code fails the checks):

```bash
.venv/bin/python -m emberforge code <run id>
```

Export every model call, with full prompts and responses, for the hackathon's required usage trace:

```bash
.venv/bin/python -m emberforge trace --out trace-export
```

This writes `trace.jsonl` (one line per call) and `trace-summary.md` (calls, tokens, cached and reasoning tokens and cost per stage). Add `--no-content` to leave out the prompts. Traces live under the git-ignored `.emberforge/`.

Check spending at any time:

```bash
.venv/bin/python -m emberforge budget
```

## Sandbox

Generated code runs in Docker by default (Docker Desktop or OrbStack; EmberForge also looks in `~/.orbstack/bin`). Every test round gets a fresh setup:

```
your Mac 127.0.0.1:<random port>  ->  relay container  ->  private network  ->  app container
```

- **App container:** attached only to a private Docker network created with `--internal`, so it cannot reach the internet, this Mac or your local network. It also runs with a read-only file system, no Linux privileges, a non-root user, and memory, CPU and process limits.
- **Relay container:** a fixed 40-line forwarder (`emberforge/templates/relay/relay.py`) that passes traffic from 127.0.0.1 to the app's port and nothing else. It is our code, never the model's, and is locked down the same way.
- **Clean-up:** both containers, the network and the image are removed after every round, including when the app fails to start. If EmberForge itself is killed mid-run (Ctrl-C, a crash, a reboot), run `emberforge cleanup` (add `--dry-run` to only list): every resource is labelled with the process that created it, and only those whose process has died are removed.

`docker build` still downloads packages while building the image. At that point only the fixed Dockerfile and package list are used; model-written code is copied in but not run.

`tests/test_sandbox_network.py` checks all of this against real containers (it is skipped without Docker): the app cannot resolve or connect to internet addresses, this Mac or a local router, and a control check confirms the same probe does connect from the normal network.

Without Docker you can run code you trust (such as the sample) as a local process:

```bash
.venv/bin/python -m emberforge test examples/todo_api --sandbox local --unsafe-local
```

Do not use local mode for model-generated code.

## Budget

Every model call goes through `Gateway`, which refuses a call if its worst case (prompt plus maximum output) could take total spending past `EMBERFORGE_BUDGET_USD`, and logs actual token use to SQLite. If prices are not set in `.env`, it assumes high prices so the cap is never overrun.

EmberForge calls Muse Ember (`muse-ember-1.0`) through the Meta Model API's OpenAI-compatible Chat Completions endpoint, `https://api.meta.ai/v1/chat/completions`. The guard prices cached input tokens at the cached rate, and bills a request over 200K input tokens at the long-context rate for all its tokens, as Meta does. Rate limits and server errors are retried with backoff, and failed calls are not counted as spending. Reasoning effort defaults to `low` (the API's own default is `max`, and reasoning tokens are billed as output). Check the key and settings with one tiny call:

```bash
.venv/bin/python -m emberforge ping
```

## Tests

```bash
.venv/bin/python -m pytest -q
```

Unit tests are split by area: `test_budget.py`, `test_sandbox.py`, `test_repairforge.py` and `test_runner.py`. `tests/test_loop.py` runs the whole loop on the sample with a stand-in model that returns a fix, and checks the run ends `verified`, the repair prompt never contained hidden tests, and the original sample was not modified.
