# EmberForge

**Build, test, repair and measure APIs in one place, with Meta Muse Ember.**

Requirements in (text, a whiteboard photo, a PDF or a voice note); an independently tested,
verified API out; and a clear view of the quality of the requirements, the code and the tests.
No Postman, no Bruno, no separate test tooling.

## The problem

A team building APIs writes code in one tool, tests it in another and reviews it somewhere else.
AI makes writing code faster, but a team lead still can't answer three questions:

1. Is the code good?
2. Are the tests good?
3. Were the requirements clear enough to build from?

## What EmberForge does

```
requirements (text, image, PDF or audio)
  -> SpecForge        OpenAPI contract + acceptance criteria + what the requirements leave open
  -> scenarios        tests written from the contract before any code exists; 30% locked away
  -> CodeForge        the API (FastAPI), checked before it runs
  -> test loop        isolated Docker sandbox: spec tests, scenario tests, contract tests
       -> RepairForge fixes failures; a fix that makes things worse is rolled back
  -> hidden tests     the code never saw them
  -> quality gate     verified / visible-only / failing, with the reasons
  -> report.html      code quality, test coverage, requirements checklist, cost
```

Only four steps call the model. Every check, test, decision and measurement around them is
deterministic code: the model proposes, EmberForge verifies. See
[docs/architecture.md](docs/architecture.md).

## Results (all from real Muse Ember runs)

**Benchmark: 10 APIs, same first draft and same locked tests, three ways to fix them**
([bench/results/2026-11-28/results.md](bench/results/2026-11-28/results.md)):

| Approach | Verified | Mean hidden-test pass | Cost per verified API |
|---|---|---|---|
| One-shot (no repair) | 1 / 10 | 61% | $0.168 |
| Full regeneration on failure | 2 / 10 | 100% | $0.111 |
| **EmberForge targeted repair** | **6 / 10** | **100%** | **$0.040** |

**Scale run: 40 business domains in one go**
([scale/results/2026-11-29/results.md](scale/results/2026-11-29/results.md)). Muse Ember wrote the
requirements for 40 domains (bakery orders, car rental, vaccination queues, ...), then each one
went through the full pipeline, three builds at a time:

| Measure | Value |
|---|---|
| Verified | **32 of 40** (2 more visible-only, 3 failing tests, 3 stopped before code) |
| Total cost | $0.95, **$0.030 per verified API** |
| Time | 23 minutes; median 91 s per API |
| Tests | median first draft 16% passing; mean hidden-test pass rate 99% |
| Repairs / rollbacks | 39 / 2 |

The three that stopped before any code did so because the test writer's answer failed the checks
twice (a path missing its action, `/slots/x` for `/slots/x/cancel`, and an answer cut off): EmberForge
refuses to lock tests it cannot trust rather than build against them.

**Single builds:**

| Input | Result |
|---|---|
| Inventory API, clear requirements | first draft 15/78 tests, 78/78 after 2 repairs, 27/27 hidden, $0.021 |
| Inventory API, vague one-paragraph requirements | 0 of 9 requirement areas specified; 9/74 → 74/74 after 3 repairs; much more complex code |
| Library API from a whiteboard image | 45/45 visible, 16/16 hidden on the first draft, $0.011 |
| Library requirements from a spoken voice note | every rule transcribed, "four oh four" as 404 |
| `check` on a hand-written app with 2 planted bugs | found both, plus a third real one, in 55 s for $0.007 |
| `check` on a real app from another hackathon (Emergency Dispatch Copilot, FastAPI) | 58/67 visible, 19/22 hidden for $0.009; found undocumented 400/404/409 responses and `false` accepted as an incident id, and showed its README never lists the valid fact field names |
| Mutation testing, inventory API | the tests caught 9 of 12 planted bugs; `suggest-tests` wrote tests that catch the 2 real misses |

## Quick start

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv -e .
cp .env.example .env                       # add your Meta Model API key
.venv/bin/python -m emberforge ping         # one tiny call to check the key
.venv/bin/python -m emberforge build examples/requirements/todo.md
.venv/bin/python -m emberforge studio      # or the same in the browser, at http://127.0.0.1:8765
```

Docker Desktop or OrbStack must be running: generated code only ever runs in the sandbox.

## Commands

| Command | What it does |
|---|---|
| `studio` | **EmberForge Studio**, a local web workspace: type, speak or upload requirements, watch the real build log live, read the generated code, send requests to the API in the sandbox (no Postman), open the quality and team reports, and reopen any past build |
| `build <requirements>` | Requirements (`.md`, image, `.pdf`, `.wav`, `.mp3`) to a verified API; final code in the run's `final/` folder |
| `check <app> <requirements> [--token NAME=TOKEN]` | **Test an API your team already wrote**: tests from the requirements against its real endpoints. Your folder is never changed; `--repair N` suggests fixes on a copy |
| `coach <requirements>` | **Before building**: the 9-area requirements checklist, the decisions only the team can make, and an improved draft with every assumption marked "(suggested)" |
| `serve <run id>` | Run a build's API in the sandbox for manual requests (FastAPI's interactive `/docs` page) |
| `mutate <run id>` | Plant small bugs in a verified build; report which ones the tests catch |
| `suggest-tests <run id>` | Write the tests a build is missing, and show which surviving bugs they catch. Never added automatically |
| `team` | `team-report.html`: every build by project, requirements clarity next to outcomes |
| `bench` | One-shot vs full regeneration vs targeted repair across 10 APIs |
| `scale` | Write requirements for many business domains and build them all |
| `read <file>` | Show what Muse Ember reads from an image, PDF or audio file |
| `trace` | Export every model call (prompts, tokens, cost) for review |
| `budget`, `cleanup`, `ping` | Spending so far; remove leftovers from killed runs; check the key |

The single stages are also available: `spec`, `scenarios`, `code`, and `test` for a project folder.

## Why "verified" can be trusted

- **Tests come before code**, written from the contract only. CodeForge and RepairForge never see them.
- **Impossible tests are rejected** before they're locked: bodies are checked against the spec's
  own rules, expected values against the response schema, and scenarios get their own users and
  data so they can't interfere with each other.
- **Hidden tests** (30%, every acceptance criterion keeping a visible one) run last, only if the
  locked files' fingerprints still match.
- **Contract tests** compare the running app with the locked spec every round (endpoints, logins,
  status codes, field types and declared limits), so a repair can't quietly change the API.
- **Rollback**: a repair is kept only if it helps without breaking the contract; otherwise the
  best earlier code is restored and the next repair is told what broke.
- **One quality gate** decides the status, and the report says why.

"Verified" means the code matches the contract EmberForge wrote and passes tests it never saw.
It does not mean the contract matches what the business needs: that is what the requirements
checklist and `coach` are for.

## For a team lead

Every build's `report.html` shows code quality before and after repair (Ruff, Bandit, Radon),
which kinds of test each endpoint has, and the requirements checklist with quotes as evidence.
`emberforge team` rolls every build up by project, with requirements clarity next to first-draft
pass rate, repairs, complexity and cost. Everything is measured, never scored by a model, and
"-" means not measured. It is grouped by project on purpose: to find where requirements or tests
need work, not to rank people.

## Safety and cost

- **Sandbox:** the app runs on a private Docker network with no route out (no internet, no host,
  no LAN), a read-only file system, no Linux privileges, a non-root user and resource limits. A
  fixed relay is the only way in. Proven by real-container tests (`tests/test_sandbox_network.py`).
- **Code checks** on every draft and repair: allowed imports only; no file, process or network
  access; no `eval`/`exec`/`open`; no escape attributes. The Dockerfile and packages come from a
  fixed template, never the model.
- **Budget guard:** every call goes through one gateway that prices it at Meta's published Muse
  Ember rates (cached and long-context included) and refuses it before sending if it could pass
  `EMBERFORGE_BUDGET_USD` ($8 by default; Meta's spend alert only emails). Every billed call is
  traced; `emberforge trace` exports them all.

## Limits

- Generated APIs are Python/FastAPI with in-memory storage.
- Video requirements are not supported: Meta's docs do not yet show the Chat Completions format.
- `check` needs the app's test logins (`--token`) when its endpoints require a login.

## Development

```bash
.venv/bin/python -m pytest -q     # about 320 tests; Docker tests skip without Docker
```

Built during the Meta Muse Ember Hackathon (Nov 23 – Dec 2, 2026); the git history shows every
step. Every model call EmberForge makes uses `muse-ember-1.0` through the Meta Model API.
