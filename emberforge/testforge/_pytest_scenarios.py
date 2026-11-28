"""Pytest entry point for scenario tests. Started by runner.py, configured by environment."""
import json
import os

import httpx
import pytest

from emberforge.schemas import Scenario
from emberforge.testforge.scenarios import run_scenario

BASE_URL = os.environ["EF_BASE_URL"]
SCENARIOS = [Scenario.model_validate(s) for s in json.loads(open(os.environ["EF_SCENARIOS"]).read())]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.name for s in SCENARIOS])
def test_scenario(scenario):
    with httpx.Client(base_url=BASE_URL, timeout=10) as client:
        run_scenario(client, scenario)
