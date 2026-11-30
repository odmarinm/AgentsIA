"""Guardrails: which files an agent may read and write.

An agent decides on its own which tools to call and with which arguments, so every
tool that touches the disk goes through these checks. They are plain Python (no AI),
which means they are deterministic and covered by unit tests (tests/test_sandbox.py).
"""
from pathlib import Path

from ai_agents.config import ROOT_DIR

# The agent can read anything in the project except secrets and generated/heavy folders.
READ_BLOCKED_PARTS = {".env", ".git", ".venv", "__pycache__", ".idea", "allure-report"}

# The agent can only write under these folders...
WRITABLE_DIRS = ("features", "src")
# ...and only these file types.
WRITABLE_SUFFIXES = {".py", ".feature", ".json"}

# Existing (human-written) files are read-only for the agent, except these ones,
# where adding new entries is a normal part of covering a new resource.
EDITABLE_EXISTING_FILES = {"src/enums/endpoint.py", "src/enums/__init__.py"}


class GuardrailError(Exception):
    """Raised when an agent tries to do something it is not allowed to do.

    The tool runner sends the message back to the model as an error tool_result,
    so the agent learns the rule and can change its plan.
    """


def resolve_in_project(relative_path: str) -> Path:
    """Resolve a path given by the agent and make sure it stays inside the project."""
    path = (ROOT_DIR / relative_path).resolve()
    if not path.is_relative_to(ROOT_DIR):
        raise GuardrailError(f"Path '{relative_path}' is outside the project.")
    return path


def relative(path: Path) -> str:
    return path.relative_to(ROOT_DIR).as_posix()


def check_readable(relative_path: str) -> Path:
    path = resolve_in_project(relative_path)
    blocked = READ_BLOCKED_PARTS.intersection(path.relative_to(ROOT_DIR).parts)
    if blocked:
        raise GuardrailError(f"Reading '{relative_path}' is not allowed ({', '.join(sorted(blocked))}).")
    return path


def check_writable(relative_path: str, created_by_agent: set[str]) -> Path:
    """Validate a write. `created_by_agent` holds files created by the agent in this session."""
    path = resolve_in_project(relative_path)
    rel = relative(path)
    if path.parts[len(ROOT_DIR.parts)] not in WRITABLE_DIRS:
        raise GuardrailError(f"Writing is only allowed under {', '.join(WRITABLE_DIRS)}/ (got '{rel}').")
    if path.suffix not in WRITABLE_SUFFIXES:
        raise GuardrailError(f"File type '{path.suffix}' is not allowed. Allowed: {sorted(WRITABLE_SUFFIXES)}.")
    if path.exists() and rel not in created_by_agent and rel not in EDITABLE_EXISTING_FILES:
        raise GuardrailError(
            f"'{rel}' is an existing human-written file and is read-only. "
            "Create a new file instead (e.g. a new steps or validator module)."
        )
    return path
