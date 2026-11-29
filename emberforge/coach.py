"""`emberforge coach`: find what vague requirements are missing, before anything is built.

One Muse Ember call returns the requirements checklist (9 areas, with evidence), the decisions
only the team can make, concrete text to add for each gap, and an improved draft. Nothing is
applied: the draft is written next to the original as <name>.improved.md, with every assumption
marked "(suggested)", for a person to review and accept.
"""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from .gateway import Gateway
from .schemas import REQUIREMENT_AREAS, RequirementCheck, complete_checklist
from .specforge import load_requirements

PROMPTS = Path(__file__).parent / "prompts"


class Suggestion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    area: str
    add: str


class Coaching(BaseModel):
    model_config = ConfigDict(extra="ignore")
    checklist: list[RequirementCheck] = []
    questions: list[str] = []
    suggestions: list[Suggestion] = []
    improved: str


def _parse(original: str):
    def parse(answer: object):
        if isinstance(answer, dict) and isinstance(answer.get("checklist"), list):
            kept = []
            for item in answer["checklist"]:  # a malformed entry must not fail the whole answer
                try:
                    kept.append(RequirementCheck.model_validate(item))
                except ValidationError:
                    pass
            answer = {**answer, "checklist": kept}
        try:
            c = Coaching.model_validate(answer)
        except ValidationError:
            return None, ['the answer must be JSON with "checklist", "questions", "suggestions" and "improved"']
        problems = []
        if len(c.improved.strip()) < max(80, len(original) // 2):
            problems.append('"improved" must be the full requirements, keeping everything the team wrote')
        c.checklist = complete_checklist(c.checklist)
        c.questions = c.questions[:8]
        return c, problems
    return parse


def coach(gateway: Gateway, path: Path) -> Coaching:
    reqs = load_requirements(path)
    return gateway.ask_checked(run_id=None, stage="coach", label="Requirements coach",
                               system=(PROMPTS / "coach.md").read_text(),
                               user=f"Requirements as written:\n\n{reqs.text}", parse=_parse(reqs.text),
                               max_tokens=12000)


def render(c: Coaching, source: Path) -> str:
    counts = {s: sum(i.status == s for i in c.checklist) for s in ("specified", "partly", "missing")}
    lines = [f"# Requirements coaching: {source.name}", "",
             f"**{counts['specified']} of {len(REQUIREMENT_AREAS)} areas specified**, {counts['partly']} partly, "
             f"{counts['missing']} missing.", "",
             "| Area | Status | Evidence |", "|---|---|---|",
             *[f"| {i.area} | {i.status} | {i.evidence.replace('|', '/')[:160]} |" for i in c.checklist], ""]
    if c.questions:
        lines += ["## Decisions for the team", "", *[f"- {q}" for q in c.questions], ""]
    if c.suggestions:
        lines += ["## Suggested additions", "", *[f"- **{s.area}:** {s.add}" for s in c.suggestions], ""]
    lines += [f"An improved draft is in `{source.stem}.improved.md`. Every assumption in it is marked "
              "\"(suggested)\": review and confirm them before building.", ""]
    return "\n".join(lines)


def write(c: Coaching, source: Path) -> tuple[Path, Path]:
    source = Path(source)
    report = source.with_name(f"{source.stem}.coaching.md")
    improved = source.with_name(f"{source.stem}.improved.md")
    report.write_text(render(c, source))
    improved.write_text(c.improved.strip() + "\n")
    return report, improved
