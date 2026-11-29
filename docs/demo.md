# EmberForge: 3-minute demo script

Everything shown was built during the hackathon (repo created Nov 28; the git history shows
each step). Numbers in [brackets] come from `bench/results/<date>/results.md` and the run's
`report.md`. Fill them in from the real files; never round up or estimate.

## Before recording

1. OrbStack running; `.venv/bin/python -m emberforge cleanup --dry-run` shows nothing.
2. Run the build once beforehand so a finished `report.html` is ready to open:
   `.venv/bin/python -m emberforge build examples/requirements/inventory.md`
3. Open in tabs: the requirements file, a terminal, OrbStack's Containers tab, the finished
   `report.html`, `bench/results/<date>/results.md`, `trace-export/trace-summary.md`.
4. Terminal font large; window about 1280 wide.

## Script

### 0:00–0:20 · The problem
**Show:** `examples/requirements/inventory.md`, scrolled slowly.
**Say:** "Generating an API with AI is easy. Knowing whether it is right is not. EmberForge
takes plain-English requirements and returns an API it has tested, repaired and verified
against tests the code never saw, using only Muse Ember, for about two cents."

### 0:20–0:55 · One command
**Show:** run `emberforge build examples/requirements/inventory.md`; speed up the waiting 4–8×
in editing. Cut to OrbStack's Containers tab as a sandbox appears and disappears.
**Say:** "Muse Ember writes the spec and acceptance criteria, then the tests, from the contract
alone, before any code exists. Thirty percent are locked away as hidden tests. Then it writes
the code. Everything runs in a Docker sandbox with no internet access."

### 0:55–1:30 · Repair, safely
**Show:** the terminal rounds: "Round 0: visible [15/78] … Repair 1 … Round 2: visible
[78/78] (fixed [39], broke 0)". Then the report's Rounds table.
**Say:** "The first draft failed most tests: a login bug. RepairForge read the failing tests and
the server's own error log and fixed it. Every repair is checked: if it breaks anything that
passed, it is rolled back automatically. And a contract test checks that repairs never quietly
change the API."

### 1:30–2:05 · Proof, not promises
**Show:** `report.html`, top to bottom: the green VERIFIED box and its reasons; code quality
before and after; the coverage grid; the requirements review.
**Say:** "Verified means every visible test, every contract check and every hidden test passed,
with the locked tests untouched. The report measures code quality with Ruff, Bandit and Radon,
shows which kinds of test each endpoint has, and lists every assumption Muse Ember had to make,
so a person knows exactly what to check."

### 2:05–2:40 · Does targeted repair matter?
**Show:** `results.md` Summary table.
**Say:** "We benchmarked [10] APIs, from todo lists to hotel bookings with overlapping dates.
Each starts from the same first draft and the same locked tests. One-shot generation verified
[x] of [10]. Regenerating the whole file on failure verified [y]. EmberForge's targeted repair
verified [z], at [$…] per verified API."

### 2:40–3:00 · Budget and close
**Show:** `trace-summary.md` (calls, tokens, cost per stage), then the Meta Usage page screenshot.
**Say:** "Every call is traced, and a budget guard refuses any call before it could pass the
cap. Meta's spend alert only sends an email; ours stops the spend. The whole benchmark cost
[$…] of our ten dollars. EmberForge: requirements in, verified API out."

## Things to say only if true in your recording
- The exact first-draft and final numbers of the run you show.
- That nothing was rolled back, or how many repairs were.
- The benchmark figures, read straight from `results.md`.
