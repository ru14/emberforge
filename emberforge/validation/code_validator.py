"""Static checks on model-written Python, before it is ever run.

The Docker sandbox is the real isolation. These checks are defence in depth and fast
feedback: they reject code that could not work in the sandbox (syntax errors, packages
that are not installed, no `app`) or that reaches for things an API never needs (files,
processes, the network, dynamic code execution), and they give the model precise problems
to fix on retry. The code is parsed, never imported or executed.
"""
from __future__ import annotations

import ast

ALLOWED_MODULES = {
    # installed by the fixed template
    "fastapi", "pydantic", "starlette", "typing_extensions", "annotated_types", "pydantic_core",
    # standard library modules an in-memory API may reasonably use
    "typing", "datetime", "enum", "uuid", "re", "decimal", "dataclasses", "collections",
    "itertools", "functools", "math", "threading", "secrets", "hmac", "hashlib", "string",
    "copy", "operator", "http", "json", "time", "__future__", "abc", "contextlib", "zoneinfo",
}
BANNED_CALLS = {"eval", "exec", "compile", "open", "__import__", "breakpoint", "input",
                "globals", "locals", "vars", "getattr", "setattr", "delattr"}
BANNED_NAMES = {"__builtins__", "__loader__", "__spec__"}
# Attributes used to climb out of normal code (to builtins, globals or other classes). Ordinary
# idioms such as obj.__dict__ or getattr(self, field) are allowed: the sandbox isolates the code.
BANNED_ATTRIBUTES = {"__subclasses__", "__globals__", "__code__", "__builtins__", "__bases__",
                     "__mro__", "__getattribute__", "__closure__", "__import__", "f_globals", "f_back",
                     "f_locals", "gi_frame", "tb_frame"}
TOKEN_PREFIX = "test-token-"  # generated apps accept test-token-<name> as user <name>
ATTRIBUTE_CALLS = {"getattr", "setattr", "delattr"}


def _plain_attribute(call: ast.Call) -> bool:
    """getattr/setattr/delattr unless the attribute is a literal dunder or escape name.

    A computed name (getattr(self, field)) is ordinary Pydantic code and is allowed.
    """
    if len(call.args) < 2:
        return False
    name = call.args[1]
    if isinstance(name, ast.Constant):
        return (isinstance(name.value, str) and not name.value.startswith("__")
                and name.value not in BANNED_ATTRIBUTES)
    return True


def _module_root(name: str | None) -> str:
    return (name or "").split(".")[0]


def _creates_app(tree: ast.Module) -> bool:
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) and node.value else [])
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if any(isinstance(t, ast.Name) and t.id == "app" for t in targets) and isinstance(value, ast.Call):
            func = value.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name == "FastAPI":
                return True
    return False


def check_code(source: str, *, filename: str = "main.py", require_app: bool = True,
               require_test_tokens: bool = False) -> list[str]:
    """Return a list of problems; empty means the code may be built and run in the sandbox."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as exc:
        return [f"{filename}:{exc.lineno}: syntax error: {exc.msg}"]

    problems: list[str] = []
    for node in ast.walk(tree):
        where = f"{filename}:{getattr(node, 'lineno', '?')}"
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _module_root(alias.name) not in ALLOWED_MODULES:
                    problems.append(f"{where}: import of {alias.name!r} is not allowed")
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and _module_root(node.module) not in ALLOWED_MODULES:
                problems.append(f"{where}: import from {node.module!r} is not allowed")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in BANNED_CALLS:
            if node.func.id in ATTRIBUTE_CALLS and _plain_attribute(node):
                continue  # getattr(obj, "name", default) is ordinary code
            problems.append(f"{where}: call to {node.func.id}() is not allowed"
                            + (" (not with a dunder or escape attribute name)"
                               if node.func.id in ATTRIBUTE_CALLS else ""))
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            problems.append(f"{where}: use of {node.id} is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr in BANNED_ATTRIBUTES:
            problems.append(f"{where}: access to .{node.attr} is not allowed")

    if require_app and not _creates_app(tree):
        problems.append(f"{filename}: must create the app at module level as `app = FastAPI(...)`")
    if require_test_tokens and TOKEN_PREFIX not in source:
        problems.append(f"{filename}: must accept test tokens of the form \"test-token-<name>\" "
                        "(the user is <name>)")
    return problems
