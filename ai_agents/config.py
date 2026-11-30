"""Configuration of the AI agents, read from the .env file (same file used by the test framework)."""
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR / ".env")

REPORTS_DIR = ROOT_DIR / "reports"
ALLURE_RESULTS_DIR = REPORTS_DIR / "allure-results"
ALLURE_REPORT_DIR = REPORTS_DIR / "allure-report"
AGENT_REPORTS_DIR = REPORTS_DIR / "ai-agents"
BEHAVE_JSON_FILE = REPORTS_DIR / "behave-results.json"
SPEC_FILE = Path(__file__).resolve().parent / "spec" / "petstore_swagger.json"
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

# Models that accept the server-side refusal fallback (`fallbacks="default"`).
MODELS_WITH_FALLBACKS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5"}


@dataclass(frozen=True)
class AgentSettings:
    model: str
    effort: str
    max_iterations: int
    auto_approve: bool


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "y"}


@lru_cache(maxsize=1)
def get_agent_settings() -> AgentSettings:
    return AgentSettings(
        model=os.getenv("AI_MODEL", "claude-opus-5-5"),
        effort=os.getenv("AI_EFFORT", "high"),
        max_iterations=int(os.getenv("AI_MAX_ITERATIONS", "40")),
        auto_approve=_bool("AI_AUTO_APPROVE"),
    )
