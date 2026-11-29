"""Typed data passed between pipeline stages.

Every stage reads and writes these models, and they are what gets saved to a run folder,
so a malformed value fails loudly at the boundary instead of deep inside another stage.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# Requirements and spec (used from step 2 on) ---------------------------------------

class Requirements(_Model):
    text: str
    source: str = ""  # file it was read from, if any


class AcceptanceCriterion(_Model):
    id: str = Field(pattern=r"^AC-\d+$")
    text: str
    endpoints: list[str] = []  # e.g. "POST /todos"


REQUIREMENT_AREAS = ("data", "endpoints", "success responses", "errors", "authentication",
                     "permissions", "limits", "business rules", "edge cases")
RequirementStatus = Literal["specified", "partly", "missing", "not applicable", "not assessed"]


class RequirementCheck(_Model):
    """How completely the requirements cover one area. From SpecForge, with evidence."""
    model_config = ConfigDict(extra="ignore")
    area: str
    status: RequirementStatus
    evidence: str = ""   # a short quote from the requirements, or what is missing


def complete_checklist(items: list[RequirementCheck]) -> list[RequirementCheck]:
    """One entry per known area, in a fixed order; areas the model skipped are "not assessed"."""
    by_area = {i.area.strip().lower(): i for i in items}
    return [by_area.get(a, RequirementCheck(area=a, status="not assessed")) for a in REQUIREMENT_AREAS]


class SpecBundle(_Model):
    model_config = ConfigDict(extra="ignore")  # tolerate extra keys from the model
    openapi: dict[str, Any]
    criteria: list[AcceptanceCriterion] = Field(min_length=1)
    assumptions: list[str] = Field(default=[], max_length=20)  # what SpecForge decided itself
    gaps: list[str] = Field(default=[], max_length=20)         # what the requirements leave open
    requirements_check: list[RequirementCheck] = []            # coverage of each requirement area


class SpecCheck(_Model):
    """Outcome of checking a spec. Problems block the pipeline; warnings are reported only."""
    problems: list[str] = []
    warnings: list[str] = []

    @property
    def ok(self) -> bool:
        return not self.problems


# Scenarios -------------------------------------------------------------------------

class AuthHeader(_Model):
    header: str
    value: str


class Expect(_Model):
    status: int | list[int] | None = None
    json_subset: Any = None
    json_each_subset: Any = None
    json_length: int | None = None


class Step(_Model):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str
    headers: dict[str, str] = {}
    body: Any = Field(default=None, alias="json")
    expect: Expect = Expect()
    save: dict[str, str] = {}  # variable name -> field of the JSON response

    @property
    def sends_body(self) -> bool:
        return "body" in self.model_fields_set


class Scenario(_Model):
    name: str = Field(min_length=1)
    tags: list[str] = []
    criteria: list[str] = []  # acceptance criteria this scenario checks
    hidden: bool | None = None  # None: decided by the stable hash split
    steps: list[Step] = Field(min_length=1)


class ScenarioFile(_Model):
    auth: AuthHeader | None = None  # used by spec tests on protected endpoints
    scenarios: list[Scenario]


# Test results ----------------------------------------------------------------------

TestKind = Literal["schema", "scenario", "contract"]
TestOutcome = Literal["passed", "failed", "error", "skipped"]


class TestResult(_Model):
    __test__ = False  # not a pytest test class
    id: str
    kind: TestKind
    outcome: TestOutcome
    message: str = ""

    @property
    def failed(self) -> bool:
        return self.outcome in ("failed", "error")


class Tally(_Model):
    total: int = 0
    passed: int = 0
    failed: int = 0
    pass_rate: float = 0.0


class SuiteResult(_Model):
    suite: str
    base_url: str = ""
    tests: list[TestResult] = []
    runner_output: dict[str, str] = {}  # raw pytest output, kept only if nothing was parsed

    @computed_field
    @property
    def total(self) -> int:
        return len(self.tests)

    @computed_field
    @property
    def passed(self) -> int:
        return sum(t.outcome == "passed" for t in self.tests)

    @computed_field
    @property
    def failed(self) -> int:
        return sum(t.failed for t in self.tests)

    @computed_field
    @property
    def pass_rate(self) -> float:
        return round(self.passed / self.total, 4) if self.total else 0.0

    def tally(self) -> Tally:
        return Tally(total=self.total, passed=self.passed, failed=self.failed, pass_rate=self.pass_rate)

    def failures(self) -> list[TestResult]:
        return [t for t in self.tests if t.failed]


# Repairs ---------------------------------------------------------------------------

class PatchFile(_Model):
    path: str
    content: str


class Patch(_Model):
    """What RepairForge asks the model to return."""
    model_config = ConfigDict(extra="ignore")  # tolerate extra keys from the model
    explanation: str = ""
    files: list[PatchFile]


class RepairOutcome(_Model):
    round: int
    explanation: str
    diff: str


# Runs and reports ------------------------------------------------------------------

RunStatus = Literal["verified", "visible-only", "failing"]
BuildStage = Literal["read", "spec", "scenarios", "code", "test"]


class RoundRecord(_Model):
    round: int
    passed: int
    total: int
    repair: str | None = None  # explanation of the repair made after this round
    fixed: list[str] = []       # tests this round's code fixed, compared with the best round before it
    regressed: list[str] = []   # tests that passed in the best round before it and fail now
    rolled_back: bool = False   # this round's code was discarded and the best round's restored


class CallCost(_Model):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class Finding(_Model):
    tool: str        # ruff, bandit
    code: str        # rule id, e.g. F401, B105
    severity: str    # ruff: "lint"; bandit: LOW / MEDIUM / HIGH
    file: str
    line: int
    message: str


class CodeQuality(_Model):
    """Static analysis of the app's .py files. The code is parsed, never run."""
    files: int = 0
    lines: int = 0
    lint_issues: int = 0
    security_findings: int = 0
    serious_security_findings: int = 0  # bandit MEDIUM or HIGH: always listed in full
    max_complexity: int = 0             # radon cyclomatic complexity of the worst function
    worst_function: str = ""
    avg_complexity: float = 0.0
    maintainability: float = 0.0        # radon maintainability index, 0-100 (higher is better)
    findings: list[Finding] = []
    errors: list[str] = []              # tools that could not run


class EndpointCoverage(_Model):
    endpoint: str
    scenarios: int = 0
    # None: not applicable to this endpoint (e.g. 403 on a public one); True/False: tested or not
    success: bool | None = None
    missing_auth: bool | None = None    # 401 tested
    other_user: bool | None = None      # 403 tested
    not_found: bool | None = None       # 404 tested
    invalid_input: bool | None = None   # 422 tested
    boundary: bool | None = None        # a boundary-tagged scenario exists


class TestQuality(_Model):
    __test__ = False
    endpoints: int = 0
    endpoints_covered: int = 0
    criteria: int = 0
    criteria_covered: int = 0
    scenarios: int = 0
    hidden_scenarios: int = 0
    per_endpoint: list[EndpointCoverage] = []
    gaps: list[str] = []


class RequirementsReview(_Model):
    """What SpecForge had to assume, and what the requirements leave open (same model call)."""
    assumptions: list[str] = []
    gaps: list[str] = []
    checklist: list[RequirementCheck] = []

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.checklist:
            out[c.status] = out.get(c.status, 0) + 1
        return out


class QualityEvidence(_Model):
    code_before: CodeQuality | None = None  # first draft, before any repair
    code_after: CodeQuality | None = None   # the reported (best) code
    tests: TestQuality | None = None
    requirements: RequirementsReview | None = None


class Report(_Model):
    run_id: str
    status: RunStatus
    sandbox: str
    seconds: float
    rounds: list[RoundRecord]
    visible: Tally
    hidden: Tally
    cost: CallCost
    cost_by_stage: dict[str, float] = {}
    budget_remaining_usd: float
    notes: list[str] = []
    reasons: list[str] = []      # why the quality gate chose this status
    best_round: int = 0          # the round whose code and results the run reports
    contract_checked: bool = False
    failed_stage: BuildStage | None = None  # set when a build stopped before testing finished
    final_app: str = ""                     # folder holding the reported (best) code
    quality: QualityEvidence | None = None
    failing_tests: list[TestResult] = []

    @computed_field
    @property
    def rollbacks(self) -> int:
        return sum(r.rolled_back for r in self.rounds)

    @computed_field
    @property
    def repair_rounds_used(self) -> int:
        return sum(r.repair is not None for r in self.rounds)

    @computed_field
    @property
    def initial_visible_pass_rate(self) -> float:
        first = self.rounds[0] if self.rounds else None
        return round(first.passed / first.total, 4) if first and first.total else 0.0
