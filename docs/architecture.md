# EmberForge architecture

EmberForge turns plain-English requirements into a verified API using only Muse Ember. Four
steps call the model; everything around them, every check, test, decision and measurement, is
deterministic code. That split is the design: the model proposes, the code verifies.

```
requirements.md
  │
  ├─► SpecForge ─────────────► contract check            (model: spec as YAML, then criteria)
  │     OpenAPI 3.1 spec, acceptance criteria, assumptions, open questions
  │
  ├─► scenario generator ────► scenario checks + lock    (model: tests from the contract only)
  │     visible and hidden scenarios, fingerprinted in the run store
  │
  ├─► CodeForge ─────────────► code checks               (model: main.py only)
  │
  ├─► test loop  (Docker sandbox, no internet)
  │     spec tests (Schemathesis) + scenario tests + contract tests (app vs locked spec)
  │     └─► RepairForge ─────► code checks, regression rollback   (model: fixes)
  │
  ├─► hidden tests  (only after the lock check passes)
  ├─► quality gate  verified / visible-only / failing, with reasons
  └─► report.md, report.html, report.json, final/ code, trace.jsonl
```

Shared by every stage: the **gateway** (the only path to the model: budget guard, retries,
prompt caching, trace), the **Docker sandbox**, and the **run store** (SQLite ledger, run
folders, lock fingerprints).

## What each guarantee rests on

| Guarantee | How it is enforced | Where |
|---|---|---|
| Never spend past the cap | Each call's worst case (prompt plus maximum output) is priced at Meta's rates, including the cached and long-context rates, and refused before it is sent if it could exceed the cap. Meta's own spend alert only emails. | `gateway.py` |
| Generated code cannot reach the network | The app container is on a Docker network created with `--internal`; a fixed relay script is the only way in, bound to 127.0.0.1. Proven by real-container tests, with a control that the same probe connects from the normal network. | `sandbox.py`, `templates/relay/` |
| Generated code cannot change how it is built | The model writes only `.py` files; the Dockerfile and package list come from a fixed template. Every draft and repair passes static checks (allowed imports only; no file, process or network access; no eval/exec/open/getattr). | `codeforge.py`, `validation/code_validator.py`, `validation/patch_validator.py` |
| Tests are not written to fit the code | Scenarios are written from the contract before any code exists, and CodeForge and RepairForge never see them. | `testforge/scenariogen.py` |
| Tests are possible | Every step must hit a real endpoint, save variables before use, send a body consistent with the expected status under the spec's own rules, and not depend on what other scenarios created. | `testforge/scenariogen.py` |
| Hidden tests stay hidden and unchanged | 30% are held back (every criterion keeps a visible one); both sets are written read-only and fingerprinted in the run store; hidden validation runs only if the fingerprints match. | `testforge/scenarios.py`, `testforge/scenariogen.py` |
| Repairs cannot quietly change the API | Each round, the running app's OpenAPI document is compared with the locked spec (endpoints, auth, status codes, field names and types). | `validation/contract_validator.py` |
| Repairs cannot make things worse | Every round's code is snapshotted; a repair that breaks a passing test, or leaves fewer passing, is rolled back and the next repair is told what it broke. | `testforge/regression.py` |
| "Verified" means one thing | A single function decides, with reasons. | `validation/quality_gate.py` |
| Every model call is accounted for | Full prompt, response, tokens and cost per call, exportable for the submission. | `trace.py` |

## What "verified" does and does not mean

Verified means: the code matches the contract EmberForge wrote, every visible test (spec,
scenario, contract) passes, and every hidden test the code never saw passes, with the locked
tests untouched.

It does not mean the contract matches what the business needs. A vague prompt verifies against
a contract full of guesses (in our inventory experiment: SKUs need not be unique, every read
needs a login). The requirements review lists those guesses, and the coverage table lists what
the tests do not exercise, so a person can see where to look.

## Model calls per build

| Stage | Calls | Answer | Typical cost |
|---|---|---|---|
| SpecForge, document | 1 (+1 retry) | YAML | $0.002–0.004 |
| SpecForge, criteria | 1 (+1 retry) | JSON | $0.002 |
| Scenario generator | 1 per 12 criteria (+1 retry each) | JSON | $0.004–0.012 |
| CodeForge | 1 (+1 retry) | JSON | $0.001–0.002 |
| RepairForge | 0–3 | JSON | $0.002–0.005 each |

Reasoning effort is set to `low` (the API default is `max`, and reasoning tokens bill as
output). Instructions come first in every prompt so repeated prefixes hit Meta's prompt cache.

## Lessons from real runs

Most of the checks above exist because a real Muse Ember run needed them:

- Repairs chased tests that could never pass: "invalid JSON, expect 400" with a body that is
  always valid JSON; "101 characters" that was really 100; "the inventory is empty" on a shared
  server; list checks on an object response. All are now rejected before any code is written.
- A repair turned an integer id into a string to satisfy a test the runner had built wrongly;
  the contract test now catches that kind of drift.
- Second repairs broke working code; rollback now keeps the best round.
- On larger APIs, JSON output mode made the model miscount braces and once loop on whitespace
  until the token limit; the spec is now written as YAML, in two smaller calls.
