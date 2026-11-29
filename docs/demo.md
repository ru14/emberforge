# EmberForge: 3-minute demo script

Numbers in [brackets] come from the final benchmark (`bench/results/2026-11-28/results.md`) and
the build you show; copy them exactly. Every other number is from a real run (table at the end).

## Before you record

1. OrbStack running; `.venv/bin/python -m emberforge cleanup --dry-run` shows nothing.
2. Tabs ready:
   - the whiteboard image `examples/requirements/library-whiteboard.webp` (or your own photo);
   - a terminal, with `emberforge build` already run once on the image so its report is ready;
   - that build's `report.html`;
   - `.emberforge/team-report.html` (run `.venv/bin/python -m emberforge team` first);
   - `bench/results/2026-11-28/results.md`.
3. Large terminal font. Speed up the waiting parts 4–8x when editing.

---

## 0:00–0:25 · The problem

**Show:** you, or the whiteboard.

**Say:**
"We write code in one tool, test APIs in another, and as a team lead I still can't see the quality
of our requirements, our code and our tests.
AI makes development faster. But how do we know what it produces is reliable?"

## 0:25–0:40 · The solution

**Show:** the README title.

**Say:**
"That's why I built EmberForge, powered by Muse Ember.
One platform that writes, tests, repairs and measures APIs, with no Postman or Bruno."

## 0:40–1:20 · Live demonstration

**Show:** the whiteboard image, then `emberforge build examples/requirements/library-whiteboard.webp`
(sped up). Point at each line as it appears.

**Say:**
"I start with a whiteboard sketch.
EmberForge reads it and writes the API contract.
Before any code exists, it writes the tests and locks them, including hidden ones.
Then it writes the code and runs it in an isolated Docker sandbox with no internet.
The first version passes [x] of [y] tests. Muse Ember repairs the code and the tests run again.
If a repair makes things worse, it's rolled back automatically."

## 1:20–1:50 · Engineering proof

**Show:** that build's `report.html`: the VERIFIED box and its reasons, code quality, the coverage
grid, the requirements checklist.

**Say:**
"EmberForge doesn't let the model declare success.
Independent tests decide, including hidden tests the code never saw, and a contract check makes
sure repairs never quietly change the API.
It also measures complexity, security findings and test coverage.
And it tests the tests: on our inventory API, mutation testing planted 12 small bugs and the
tests caught 9."

## 1:50–2:15 · The team lead view

**Show:** `team-report.html`, then the vague inventory build's requirements checklist.

**Say:**
"As a lead, I can connect requirement quality to engineering outcomes.
This vague request ('build an inventory API with validation and error handling') covers 0 of 9
requirement areas.
In our comparison, it needed more repair rounds and produced noticeably more complex code than
the clear version. Now I can show my team what to write down before we start."

## 2:15–2:40 · Benchmark

**Show:** the Summary table in `results.md`.

**Say:**
"I compared three approaches on [10] APIs, from the same starting code and the same locked tests:
generating once, regenerating the whole file, and targeted repair.
[Read the three verified counts and the cost per verified API straight from the table.]"

## 2:40–3:00 · Closing

**Show:** the trace summary, the Meta Usage screenshot, then the closing slide.

**Say:**
"Every model call is tracked, every repair is checked, and every dollar is accounted for:
[$…] of our ten dollars.
EmberForge shows how a small, affordable model can deliver measurable engineering quality,
through independent checks and smart feedback loops."

**Closing slide:**

> **EmberForge**
> Build. Test. Repair. Measure. Improve.
> One model. One platform. Measurable engineering quality.
> Powered by Meta Muse Ember.

---

## Words to use, and to avoid

| Say | Don't say |
|---|---|
| "independently tested and verified against its acceptance criteria" | "proven", "bug-free", "guaranteed" |
| "in our comparison", "in these runs" | "vague prompts cause bad code" (one comparison is not proof) |
| "a whiteboard sketch" (for the generated image) | "my whiteboard" |
| FastAPI's interactive docs page, if shown at all | presenting `/docs` as an EmberForge feature |

Keep the team report to about 25 seconds: the build engine is the product.

## What makes this demo stand out

- **Multimodal:** a whiteboard sketch becomes a working API.
- **Agentic:** it tests, repairs and retries on its own.
- **Trust:** locked and hidden tests, a contract check, independent validation, regression rollback.
- **Engineering intelligence:** requirement, code and test quality connected in one place.
- **Cost:** real benchmark results and every cent traced.

## Real numbers you can already use

| What | Number | Source |
|---|---|---|
| Inventory API, clear requirements | first draft 15/78 tests, 78/78 after 2 repairs, 27/27 hidden, $0.021 | real build |
| Inventory API, vague requirements | 0 of 9 requirement areas specified; 3 repairs (9/74 → 74/74); worst function complexity 32 vs 11 for the clear version | real builds, one comparison |
| Mutation testing, inventory | 9 of 12 planted bugs caught; 1 harmless change, 2 real gaps | `emberforge mutate` |
| Reading a whiteboard or PDF | every requirement kept, about $0.0005 per read | `emberforge read` |
| One verified API | about $0.01–0.03 and 1.5–3 minutes | real builds |
