"""Run the Behave suite and summarize the result in a compact form an agent can reason about.

The full output of a run can be thousands of lines; sending all of it to the model would
waste tokens (money) and bury the signal. The summary keeps only what matters: totals,
failed scenarios with the failed step and its error, and undefined steps.
"""
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from ai_agents.config import BEHAVE_JSON_FILE, ROOT_DIR

MAX_ERROR_CHARS = 1500
MAX_OUTPUT_TAIL_CHARS = 3000
BEHAVE_TIMEOUT_SECONDS = 600
STEPS_DIR = ROOT_DIR / "features" / "steps"
# @given('...'), @when("..."), @then(...), @step(...)
STEP_DECORATOR = re.compile(r"""^@(given|when|then|step)\(('|")(.*)\2\)$""")


def _behave_command(*args: str) -> list[str]:
    return [sys.executable, "-m", "behave", *args]


def run_behave(tags: str | None = None) -> dict[str, Any]:
    """Run behave and summarize it.

    behave.ini already sets the `pretty` (stdout) and Allure formatters; formatters given on
    the command line are ADDED to those, so only the JSON formatter is added here.
    """
    BEHAVE_JSON_FILE.parent.mkdir(parents=True, exist_ok=True)
    BEHAVE_JSON_FILE.unlink(missing_ok=True)
    args = ["-f", "json", "-o", str(BEHAVE_JSON_FILE)]
    if tags:
        args.append(f"--tags={tags}")
    completed = subprocess.run(
        _behave_command(*args),
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=BEHAVE_TIMEOUT_SECONDS,
    )
    summary = summarize_behave_json(BEHAVE_JSON_FILE)
    summary["exit_code"] = completed.returncode
    summary["tags"] = tags or "(all)"
    if completed.returncode != 0:
        output = completed.stdout + completed.stderr
        summary["output_tail"] = output[-MAX_OUTPUT_TAIL_CHARS:]
    return summary


def _error_text(result: dict[str, Any]) -> str:
    message = result.get("error_message", "")
    if isinstance(message, list):
        message = "\n".join(message)
    return message[-MAX_ERROR_CHARS:]


def summarize_behave_json(json_file: Path) -> dict[str, Any]:
    if not json_file.exists() or not json_file.read_text(encoding="utf-8").strip():
        return {"totals": {}, "failed_scenarios": [], "note": "No JSON results (behave did not run any feature?)."}

    features = json.loads(json_file.read_text(encoding="utf-8"))
    totals: Counter[str] = Counter()
    failed: list[dict[str, Any]] = []
    undefined_steps: list[str] = []

    for feature in features:
        for element in feature.get("elements", []):
            if element.get("type") == "background":
                continue
            status = element.get("status", "untested")
            totals[status] += 1
            for step in element.get("steps", []):
                result = step.get("result", {})
                step_text = f"{step.get('keyword', '').strip()} {step.get('name', '')}"
                if result.get("status") == "undefined":
                    undefined_steps.append(step_text)
                if result.get("status") in {"failed", "error"}:
                    failed.append(
                        {
                            "feature": feature.get("name"),
                            "scenario": element.get("name"),
                            "location": element.get("location"),
                            "failed_step": step_text,
                            "error": _error_text(result),
                        }
                    )

    return {
        "totals": dict(totals),
        "failed_scenarios": failed,
        "undefined_steps": sorted(set(undefined_steps)),
    }


def list_step_definitions(steps_dir: Path = STEPS_DIR) -> str:
    """Every step definition already available (keyword, pattern, file:line), so the agent reuses them.

    Read from the source code instead of running behave: no side effects on the reports.
    """
    lines = []
    for file in sorted(steps_dir.glob("*.py")):
        source = file.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(source, 1):
            match = STEP_DECORATOR.match(line.strip())
            if match:
                keyword, pattern = match.group(1), match.group(3)
                lines.append(f"@{keyword}({pattern})  # {file.relative_to(ROOT_DIR).as_posix()}:{number}")
    return "\n".join(lines) or "(no step definitions found)"
