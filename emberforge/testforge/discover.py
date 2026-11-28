"""Find the endpoints of a running API from its OpenAPI document."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import httpx

METHODS = ("get", "post", "put", "patch", "delete")


@dataclass
class Endpoint:
    method: str
    path: str
    summary: str
    requires_auth: bool
    responses: list[str]


def fetch_spec(base_url: str) -> dict:
    r = httpx.get(base_url + "/openapi.json", timeout=10)
    r.raise_for_status()
    return r.json()


def endpoints(spec: dict) -> list[Endpoint]:
    global_security = bool(spec.get("security"))
    found = []
    for path, item in sorted(spec.get("paths", {}).items()):
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            found.append(Endpoint(
                method=method.upper(),
                path=path,
                summary=op.get("summary") or op.get("operationId") or "",
                requires_auth=bool(op.get("security", global_security)),
                responses=sorted(op.get("responses", {}).keys()),
            ))
    return found


def as_dicts(eps: list[Endpoint]) -> list[dict]:
    return [asdict(e) for e in eps]
