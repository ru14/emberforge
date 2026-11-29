# EmberForge: demo speech (about 2:55)

Read at a calm pace; pause at each line break. [Brackets] are filled from the build you show.
Benchmark and scale figures are real (bench/results/2026-11-28/results.md, scale/results/2026-11-29/results.md).

---

**[0:00 · A real Monday]**
*(Show: a chat message or email: "Can we have the library lending API by Friday?")*

Monday morning. Our product team sends me this: a library lending API, needed by Friday.
Members borrow books. Nobody can hold more than three. You can't return someone else's loan.

Normally, one developer writes it, another tests it in Postman, and I review it.
And even then, as the team lead, I can't really answer:
is the code good, are the tests good, and was the request even clear?

**[0:30 · One command]**
*(Show for 5 seconds: the whiteboard sketch from the planning meeting. Then the terminal.)*

So I built EmberForge, on Muse Ember.
I give it the sketch from our planning meeting. One command.

**[0:40 · Watch it work]**
*(Show the build, sped up. Point at each line.)*

Muse Ember reads the sketch and writes a precise API contract.
Before any code exists, it writes the tests, and locks some away where the code can never see them.
Then it writes the code and runs it in a sandbox with no internet.

The first version passes only [6 of 55] tests: a login bug on every request.
Muse Ember reads the error log, fixes it, and runs everything again.

**[1:10 · The twist]**
*(Show the report's rounds table, or a rolled-back round.)*

Here's what I care about. In one of our runs, the AI found a shortcut:
to make a test pass, it quietly changed what the API returns.
EmberForge caught it. The contract check failed, and the change was rolled back automatically.
The AI doesn't get to mark its own homework.

**[1:35 · Proof]**
*(Show report.html: VERIFIED, then code quality and test coverage.)*

Now every test passes, including the hidden ones.
And I get a report: code quality, security, which tests exist for each endpoint.
EmberForge even tests the tests. It plants small bugs in the code; on our inventory API,
the tests caught 9 out of 12.

**[2:00 · What I see as a lead]**
*(Show the vague prompt's requirements checklist.)*

Now the request that usually hurts us: "Build an inventory API with validation and error handling."
EmberForge flags it: zero of nine requirement areas actually specified.
In our comparison, it needed more fixes and produced noticeably more complex code.
Now I can show my team exactly what to write down before we start.

**[2:25 · Does it work?]**
*(Show the benchmark summary table.)*

We tested ten real-world APIs. Same starting code, same locked tests.
Generating once: 1 of 10 verified. Regenerating the whole file: 2 of 10.
EmberForge's targeted repair: 6 of 10, at about four cents per verified API.
Then forty businesses in one go: 32 verified in 23 minutes, three cents each.

**[2:45 · Close]**
*(Show the closing slide.)*

Every call tracked, every fix checked, every cent accounted for.
EmberForge: build, test, repair, measure. One model, one platform.
Powered by Meta Muse Ember.

---

## Notes

- About 440 words: roughly 2:55 at a calm pace. If you run long, shorten "The twist" first.
- "In one of our runs" is true: the contract test caught a repair changing an id from a number
  to text, and another changing a limit. Show either run's report if you can, or say it as told.
- Use "verified", "independently tested". Never "proven" or "bug-free".
- The chat message in the opening is a re-enactment: show it as "a request like this", not as a
  screenshot of a real colleague.
