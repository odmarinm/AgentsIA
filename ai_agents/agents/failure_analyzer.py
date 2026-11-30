"""Failure Analysis Agent.

Goal: triage the failed tests of the last run, the way a QA engineer does every morning:
"is this a product bug, a broken test, the environment, or flakiness?".

  1. Reads the failed tests from reports/allure-results (steps, error, HTTP evidence).
  2. Reads the test code and the Swagger contract to understand the intent of the test.
  3. Can reproduce the failing request against the real API (e.g. to detect flakiness).
  4. Submits one structured diagnosis per failed test.
  5. The diagnosis is written into the Allure report (attachment + category + tag)
     and into a Markdown triage report.
"""
import json
from datetime import datetime
from typing import Literal

from anthropic import beta_tool

from ai_agents.agents.base import AgentRun, load_prompt, run_agent
from ai_agents.config import AGENT_REPORTS_DIR, ROOT_DIR, AgentSettings
from ai_agents.tools import allure_tools, http_tools, spec_tools
from ai_agents.tools.sandbox import GuardrailError, check_readable

Category = Literal["PRODUCT_BUG", "SPEC_MISMATCH", "TEST_BUG", "ENVIRONMENT", "FLAKY", "NEEDS_INVESTIGATION"]
Confidence = Literal["high", "medium", "low"]
MAX_FILE_CHARS = 20000


class AnalyzerToolbox:
    def __init__(self) -> None:
        self.failed_tests = {test["test_id"]: test for test in allure_tools.collect_failed_tests()}
        self.analyses: dict[str, dict[str, str]] = {}

    def list_failed_tests(self) -> str:
        """List the failed/broken tests of the last run: id, name, tags and error message."""
        overview = [
            {
                "test_id": test["test_id"],
                "name": test["name"],
                "status": test["status"],
                "tags": test["tags"],
                "message": test["message"][:600],
            }
            for test in self.failed_tests.values()
        ]
        return json.dumps(overview, indent=1, ensure_ascii=False)

    def get_test_details(self, test_id: str) -> str:
        """Full evidence of one failed test: every step and sub-step, the error, the trace,
        and the HTTP request/response bodies attached to each call.

        Args:
            test_id: The test_id returned by list_failed_tests.
        """
        if test_id not in self.failed_tests:
            raise GuardrailError(f"Unknown test_id '{test_id}'. Call list_failed_tests first.")
        return json.dumps(self.failed_tests[test_id], indent=1, ensure_ascii=False)

    def read_project_file(self, path: str) -> str:
        """Read a text file of the project (feature files, steps, validators, schemas...).

        Args:
            path: File path relative to the project root, e.g. "features/user/update_user.feature".
        """
        file = check_readable(path)
        if not file.is_file():
            raise GuardrailError(f"'{path}' does not exist or is not a file.")
        return file.read_text(encoding="utf-8")[:MAX_FILE_CHARS]

    def get_api_spec(self, resource: str) -> str:
        """Get the Swagger contract of one API resource ("pet", "store" or "user").

        Args:
            resource: The resource tag.
        """
        return json.dumps(spec_tools.spec_for_resource(resource), indent=1)

    def send_http_request(self, method: str, path: str, body_json: str = "") -> str:
        """Reproduce a request against the real API to confirm a behavior or detect flakiness.

        Args:
            method: GET, POST, PUT or DELETE.
            path: Path relative to BASE_URL, starting with "/".
            body_json: Optional JSON body as a string. Empty for no body.
        """
        body = json.loads(body_json) if body_json.strip() else None
        return json.dumps(http_tools.probe(method, path, body), indent=1, ensure_ascii=False)

    def submit_test_analysis(
        self,
        test_id: str,
        category: Category,
        confidence: Confidence,
        summary: str,
        root_cause: str,
        evidence: str,
        recommended_action: str,
    ) -> str:
        """Submit the diagnosis of ONE failed test. Call it once per failed test.

        Args:
            test_id: The test_id from list_failed_tests.
            category: PRODUCT_BUG (the API is wrong), SPEC_MISMATCH (API and Swagger disagree and it is
                unclear which is right), TEST_BUG (the automation code or test data is wrong), ENVIRONMENT
                (network, DNS, server down), FLAKY (passes when reproduced, timing/eventual consistency),
                NEEDS_INVESTIGATION (not enough evidence).
            confidence: high, medium or low.
            summary: One sentence a manager can read.
            root_cause: The technical cause.
            evidence: The concrete facts (status codes, bodies, code lines) that support the diagnosis.
            recommended_action: What should be done next and by whom (dev team, QA, infra).
        """
        if test_id not in self.failed_tests:
            raise GuardrailError(f"Unknown test_id '{test_id}'.")
        self.analyses[test_id] = {
            "test_id": test_id,
            "name": self.failed_tests[test_id]["name"],
            "category": category,
            "confidence": confidence,
            "summary": summary,
            "root_cause": root_cause,
            "evidence": evidence,
            "recommended_action": recommended_action,
        }
        pending = len(self.failed_tests) - len(self.analyses)
        return f"Analysis stored. {pending} failed test(s) still without analysis."

    def tools(self) -> list:
        return [
            beta_tool(self.list_failed_tests),
            beta_tool(self.get_test_details),
            beta_tool(self.read_project_file),
            beta_tool(self.get_api_spec),
            beta_tool(self.send_http_request),
            beta_tool(self.submit_test_analysis),
        ]


def _write_triage_report(toolbox: AnalyzerToolbox, run: AgentRun) -> str:
    AGENT_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report = AGENT_REPORTS_DIR / f"failure-triage-{stamp}.md"
    counts = allure_tools.count_results()
    lines = [
        "# AI failure triage",
        "",
        f"Results of the last run: {json.dumps(counts)}",
        "",
        "## Executive summary",
        "",
        run.final_text,
        "",
        "## Failed tests",
        "",
        "| Test | Category | Confidence | Summary |",
        "|---|---|---|---|",
    ]
    for test_id, test in toolbox.failed_tests.items():
        analysis = toolbox.analyses.get(test_id)
        if analysis:
            lines.append(
                f"| {test['name']} | {analysis['category']} | {analysis['confidence']} | {analysis['summary']} |"
            )
        else:
            lines.append(f"| {test['name']} | NOT ANALYZED | - | - |")
    for analysis in toolbox.analyses.values():
        lines += [
            "",
            f"### {analysis['name']}",
            f"- **Category:** {analysis['category']} ({analysis['confidence']} confidence)",
            f"- **Root cause:** {analysis['root_cause']}",
            f"- **Evidence:** {analysis['evidence']}",
            f"- **Recommended action:** {analysis['recommended_action']}",
        ]
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(report.relative_to(ROOT_DIR))


def analyze_failures(settings: AgentSettings) -> AgentRun | None:
    toolbox = AnalyzerToolbox()
    if not toolbox.failed_tests:
        print("No failed tests in reports/allure-results: nothing to analyze.")
        return None

    task = (
        f"The last test run has {len(toolbox.failed_tests)} failed test(s). "
        "Diagnose every one of them and submit one analysis per test."
    )
    run = run_agent("failure-analyzer", load_prompt("failure_analyzer"), task, toolbox.tools(), settings)

    for analysis in toolbox.analyses.values():
        allure_tools.annotate_result(analysis)
    allure_tools.write_categories()
    print(allure_tools.generate_report())
    print(f"Triage report: {_write_triage_report(toolbox, run)}")
    return run
