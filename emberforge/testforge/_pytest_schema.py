"""Pytest entry point for spec-driven tests (Schemathesis). Started by runner.py."""
import os

import schemathesis
from hypothesis import HealthCheck, settings
from schemathesis.checks import CHECKS, load_all_checks

BASE_URL = os.environ["EF_BASE_URL"]
AUTH_HEADER = os.environ.get("EF_AUTH_HEADER", "")
AUTH_VALUE = os.environ.get("EF_AUTH_VALUE", "")
MAX_EXAMPLES = int(os.environ.get("EF_MAX_EXAMPLES", "25"))

# Checks that mostly flag framework behaviour rather than bugs in generated code:
#   allow_header_conformance / unsupported_method: FastAPI's 405 Allow header is per-route.
#   negative_data_rejection: Pydantic's lax mode accepts e.g. "true" for a bool.
#   positive_data_acceptance: requires every schema-valid request to succeed, so it always fails
#     on business rules JSON Schema cannot express (e.g. min_price must not exceed max_price).
#     Acceptance of valid input is covered by the scenario tests written from the requirements.
DEFAULT_EXCLUDED = ("allow_header_conformance,unsupported_method,negative_data_rejection,"
                    "positive_data_acceptance")
EXCLUDED_NAMES = {n.strip() for n in os.environ.get("EF_EXCLUDED_CHECKS", DEFAULT_EXCLUDED).split(",") if n.strip()}

load_all_checks()
EXCLUDED = [f for f in CHECKS.get_all() if f.__name__ in EXCLUDED_NAMES]

schema = schemathesis.openapi.from_url(BASE_URL + "/openapi.json")


@schema.parametrize()
@settings(max_examples=MAX_EXAMPLES, deadline=None,
          suppress_health_check=list(HealthCheck), derandomize=True)
def test_api(case):
    headers = {AUTH_HEADER: AUTH_VALUE} if AUTH_HEADER else None
    case.call_and_validate(headers=headers, excluded_checks=EXCLUDED)
