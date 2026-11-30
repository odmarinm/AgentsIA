"""Read the OpenAPI (Swagger 2.0) contract of the API under test."""
import json
from typing import Any

from ai_agents.config import SPEC_FILE


def load_spec() -> dict[str, Any]:
    return json.loads(SPEC_FILE.read_text(encoding="utf-8"))


def _referenced_definitions(node: Any, found: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/definitions/"):
            found.add(ref.rsplit("/", 1)[-1])
        for value in node.values():
            _referenced_definitions(value, found)
    elif isinstance(node, list):
        for item in node:
            _referenced_definitions(item, found)


def spec_for_resource(resource: str) -> dict[str, Any]:
    """Operations tagged with `resource` (pet, store, user) plus the models they use."""
    spec = load_spec()
    tags = {tag["name"] for tag in spec.get("tags", [])}
    if resource not in tags:
        raise ValueError(f"Unknown resource '{resource}'. Available: {sorted(tags)}")

    paths: dict[str, dict[str, Any]] = {}
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            if resource in operation.get("tags", []):
                paths.setdefault(path, {})[method.upper()] = operation

    definitions: set[str] = set()
    _referenced_definitions(paths, definitions)
    # Models can reference other models (Pet -> Category, Tag).
    for _ in range(3):
        _referenced_definitions({name: spec["definitions"][name] for name in definitions}, definitions)

    return {
        "basePath": spec.get("basePath"),
        "resource": resource,
        "paths": paths,
        "definitions": {name: spec["definitions"][name] for name in sorted(definitions)},
    }
