"""The quality gate: the only place that decides whether a run is verified.

verified      every visible test (spec, scenario and contract) and every hidden test passed,
              hidden tests existed, and the locked scenarios were untouched
visible-only  the visible suite passed, but hidden validation failed or could not run
failing       anything else

Every decision comes with the reasons behind it, in plain sentences for the report.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from ..schemas import RunStatus, SuiteResult


@dataclass
class GateDecision:
    status: RunStatus
    reasons: list[str] = field(default_factory=list)


def _failures_by_kind(results: SuiteResult) -> str:
    counts = Counter(t.kind for t in results.failures())
    return ", ".join(f"{n} {kind}" for kind, n in sorted(counts.items()))


def decide(*, visible: SuiteResult, hidden: SuiteResult, locks_ok: bool | None = None,
           contract_checked: bool = False) -> GateDecision:
    """locks_ok: None when the run has no locked scenario files (hand-written projects)."""
    reasons: list[str] = []

    if locks_ok is False:
        return GateDecision("failing", ["The locked scenario files changed after they were "
                                        "locked, so no result from this run can be trusted."])
    if visible.total == 0:
        return GateDecision("failing", ["No visible tests ran."])
    if visible.failed:
        reasons.append(f"{visible.failed} of {visible.total} visible tests failed "
                       f"({_failures_by_kind(visible)}).")
        if hidden.total and hidden.failed:
            reasons.append(f"{hidden.failed} of {hidden.total} hidden tests also failed.")
        return GateDecision("failing", reasons)

    reasons.append(f"All {visible.total} visible tests passed.")
    if contract_checked:
        reasons.append("The running API matches the locked spec.")
    else:
        reasons.append("No locked spec was given, so the API was not checked against one.")

    if hidden.total == 0:
        reasons.append("There were no hidden tests, so the result was not independently checked.")
        return GateDecision("visible-only", reasons)
    if hidden.failed:
        reasons.append(f"{hidden.failed} of {hidden.total} hidden tests failed: the repairs fit "
                       "the visible tests but not the held-out ones.")
        return GateDecision("visible-only", reasons)

    reasons.append(f"All {hidden.total} hidden tests passed; the code never saw them.")
    if locks_ok:
        reasons.append("The locked scenario files were unchanged.")
    return GateDecision("verified", reasons)
