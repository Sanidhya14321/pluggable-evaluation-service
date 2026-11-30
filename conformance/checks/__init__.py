"""One module per check type. Each exposes `run(spec: dict, ctx: Context) -> CheckResult`."""

from importlib import import_module

TYPES = ("file", "absent", "test", "e2e", "cli", "http", "db", "testset", "run", "arch", "manual")
_MODULE = {"e2e": "test"}  # Playwright specs share the test runner


def get(type_: str):
    if type_ not in TYPES:
        raise KeyError(f"unknown check type '{type_}' (known: {', '.join(TYPES)})")
    return import_module(f"conformance.checks.{_MODULE.get(type_, type_)}")
