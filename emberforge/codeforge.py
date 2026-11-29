"""CodeForge: locked spec + acceptance criteria -> a FastAPI app.

The model writes exactly one file, main.py. The Dockerfile and package list are copied from
templates/fastapi/ and never written by the model, so generated code cannot change how the
sandbox image is built or what gets installed. The code is checked statically
(validation/code_validator.py) before it is accepted; one retry with the problems listed.

CodeForge never sees the scenarios, visible or hidden.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from .gateway import Gateway
from .schemas import SpecBundle
from .validation.code_validator import check_code
from .validation.contract_validator import operations

PROMPTS = Path(__file__).parent / "prompts"
TEMPLATE = Path(__file__).parent / "templates" / "fastapi"
MAX_OUTPUT_TOKENS = 16000


class CodeAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    main_py: str
    notes: str = ""


def needs_auth(spec: dict) -> bool:
    return bool(spec.get("security")) or any(op.get("security") for _, _, op in operations(spec))


def _parse(require_tokens: bool):
    def parse(answer: object) -> tuple[CodeAnswer | None, list[str]]:
        try:
            code = CodeAnswer.model_validate(answer)
        except ValidationError:
            return None, ['the answer must be JSON of the form {"main_py": "<file>", "notes": "..."}']
        return code, check_code(code.main_py, require_test_tokens=require_tokens)
    return parse


def generate_code(gateway: Gateway, *, run_id: str, bundle: SpecBundle,
                  max_attempts: int = 2) -> CodeAnswer:
    """Return code that passes the static checks, or raise ContractViolation."""
    user = ("OpenAPI spec:\n" + json.dumps(bundle.openapi, indent=1) +
            "\n\nAcceptance criteria:\n" +
            "\n".join(f"- {c.id}: {c.text}" for c in bundle.criteria))
    return gateway.ask_checked(run_id=run_id, stage="code", label="CodeForge",
                               system=(PROMPTS / "code.md").read_text(), user=user,
                               parse=_parse(needs_auth(bundle.openapi)),
                               max_attempts=max_attempts, max_tokens=MAX_OUTPUT_TOKENS)


def write_app(run_dir: Path, code: CodeAnswer) -> Path:
    """Write run_dir/app/ : the model's main.py plus the fixed template files."""
    app_dir = Path(run_dir) / "app"
    if app_dir.exists():
        shutil.rmtree(app_dir)
    shutil.copytree(TEMPLATE, app_dir)
    (app_dir / "main.py").write_text(code.main_py)
    (Path(run_dir) / "code-notes.md").write_text(code.notes.strip() + "\n")
    return app_dir
