"""Test Generation Agent.

Goal: cover a resource of the API (pet, store, user) with new Behave tests that follow
the project's architecture, and leave them PASSING or with every failure explained.

It works like a QA engineer would:
  1. Reads the contract (Swagger) and the existing framework code.
  2. Explores the real API with HTTP probes (the real API can differ from Swagger).
  3. Writes the feature, steps, requests, interactor, builder... (each write needs human approval).
  4. Runs the new tests, reads the failures and fixes its own code (self-healing loop).
  5. Records any difference between Swagger and the real API as a finding.
"""
import json
from datetime import datetime

from anthropic import beta_tool

from ai_agents.agents.base import AgentRun, load_prompt, run_agent
from ai_agents.config import AGENT_REPORTS_DIR, ROOT_DIR, AgentSettings
from ai_agents.tools import behave_tools, http_tools, spec_tools
from ai_agents.tools.approval import Approver, auto_approver, console_approver
from ai_agents.tools.sandbox import GuardrailError, check_readable, check_writable, relative

MAX_FILE_CHARS = 20000
GENERATED_TAG = "@ai_generated"


class GeneratorToolbox:
    """Tools of the Test Generation Agent. State is per session (one run of the agent)."""

    def __init__(self, approver: Approver) -> None:
        self.approver = approver
        self.created_files: set[str] = set()
        self.written_files: list[str] = []
        self.findings: list[dict[str, str]] = []

    # ---- understand ------------------------------------------------------------------
    def get_api_spec(self, resource: str) -> str:
        """Get the Swagger (OpenAPI 2.0) contract of one API resource: its operations and data models.

        Args:
            resource: The resource tag: "pet", "store" or "user".
        """
        return json.dumps(spec_tools.spec_for_resource(resource), indent=1)

    def list_project_files(self, directory: str) -> str:
        """List the files of a project directory, recursively (secrets and virtualenv excluded).

        Args:
            directory: Directory relative to the project root, e.g. "src" or "features". Use "." for the root.
        """
        base = check_readable(directory)
        if not base.is_dir():
            raise GuardrailError(f"'{directory}' is not a directory.")
        files = []
        for path in sorted(base.rglob("*")):
            if path.is_file():
                try:
                    files.append(relative(check_readable(relative(path))))
                except GuardrailError:
                    continue
        return "\n".join(files) or "(empty)"

    def read_project_file(self, path: str) -> str:
        """Read a text file of the project.

        Args:
            path: File path relative to the project root, e.g. "src/requests/user_requests.py".
        """
        file = check_readable(path)
        if not file.is_file():
            raise GuardrailError(f"'{path}' does not exist or is not a file.")
        text = file.read_text(encoding="utf-8")
        return text if len(text) <= MAX_FILE_CHARS else text[:MAX_FILE_CHARS] + "\n... (truncated)"

    def list_step_definitions(self) -> str:
        """List every Behave step definition that already exists (pattern and file). Reuse them instead of duplicating."""
        return behave_tools.list_step_definitions()

    # ---- explore ---------------------------------------------------------------------
    def send_http_request(self, method: str, path: str, body_json: str = "") -> str:
        """Send one HTTP request to the API under test to observe its REAL behavior (status, headers, body).

        Use it to confirm how the API actually behaves before writing assertions.

        Args:
            method: GET, POST, PUT or DELETE.
            path: Path relative to BASE_URL, starting with "/", e.g. "/store/order/12345".
            body_json: Optional JSON body as a string, e.g. '{"id": 1}'. Empty for no body.
        """
        body = json.loads(body_json) if body_json.strip() else None
        return json.dumps(http_tools.probe(method, path, body), indent=1, ensure_ascii=False)

    # ---- act -------------------------------------------------------------------------
    def write_project_file(self, path: str, content: str) -> str:
        """Create or overwrite a file. A human reviews the diff and must approve it.

        Allowed: new .py/.feature/.json files under features/ or src/, files you created
        in this session, and src/enums/endpoint.py / src/enums/__init__.py.
        Existing human-written files are read-only.

        Args:
            path: File path relative to the project root, e.g. "features/store/place_order.feature".
            content: The complete content of the file.
        """
        file = check_writable(path, self.created_files)
        rel = relative(file)
        old = file.read_text(encoding="utf-8") if file.exists() else None
        if not self.approver(rel, old, content):
            return (
                f"The human reviewer REJECTED the write of {rel}. The file was not changed. "
                "Do not retry the same content; if unsure, finish and explain what you proposed."
            )
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        if old is None:
            self.created_files.add(rel)
        self.written_files.append(rel)
        return f"Written: {rel} ({len(content)} chars)."

    def run_behave(self, tags: str) -> str:
        """Run Behave scenarios and get a summary: totals, failed steps with their errors, undefined steps.

        Args:
            tags: Behave tag expression, e.g. "@store" or "@ai_generated and @store".
        """
        return json.dumps(behave_tools.run_behave(tags), indent=1, ensure_ascii=False)

    def record_finding(self, title: str, endpoint: str, expected: str, actual: str, evidence: str) -> str:
        """Record a difference between the Swagger contract and the real API behavior (a potential product bug).

        Args:
            title: Short title of the finding.
            endpoint: Method and path, e.g. "DELETE /store/order/{orderId}".
            expected: What Swagger documents.
            actual: What the real API does.
            evidence: Request/response that proves it.
        """
        self.findings.append(
            {"title": title, "endpoint": endpoint, "expected": expected, "actual": actual, "evidence": evidence}
        )
        return f"Finding #{len(self.findings)} recorded."

    def tools(self) -> list:
        return [
            beta_tool(self.get_api_spec),
            beta_tool(self.list_project_files),
            beta_tool(self.read_project_file),
            beta_tool(self.list_step_definitions),
            beta_tool(self.send_http_request),
            beta_tool(self.write_project_file),
            beta_tool(self.run_behave),
            beta_tool(self.record_finding),
        ]


def _write_findings(resource: str, toolbox: GeneratorToolbox, run: AgentRun) -> str:
    AGENT_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report = AGENT_REPORTS_DIR / f"test-generator-{resource}-{stamp}.md"
    lines = [f"# Test generation report: {resource}", "", "## Agent summary", "", run.final_text, ""]
    lines += ["## Files written", ""] + [f"- `{f}`" for f in dict.fromkeys(toolbox.written_files)] + [""]
    lines += ["## Findings (Swagger vs real API)", ""]
    if not toolbox.findings:
        lines.append("None.")
    for i, finding in enumerate(toolbox.findings, 1):
        lines += [
            f"### {i}. {finding['title']}",
            f"- **Endpoint:** {finding['endpoint']}",
            f"- **Swagger says:** {finding['expected']}",
            f"- **Real API:** {finding['actual']}",
            f"- **Evidence:** {finding['evidence']}",
            "",
        ]
    report.write_text("\n".join(lines), encoding="utf-8")
    return str(report.relative_to(ROOT_DIR))


def build_task(resource: str | None = None, flow: str | None = None, name: str | None = None,
               extra_instructions: str = "") -> tuple[str, str]:
    """The task sent to the agent, and the tag that identifies the new tests.

    - resource: cover one API resource (pet, store, user).
    - flow + name: automate a business flow described in plain words, which may span
      several resources (e.g. "create a pet, order it, check the order").
    """
    if flow:
        if not name:
            raise ValueError("A flow needs a short name (it becomes its tag), e.g. --name buy_pet")
        tag = name
        task = (
            f"Automate this business flow of the PetStore API end to end:\n\n{flow}\n\n"
            "It may span several resources: read the Swagger contract of every resource involved.\n"
            f"Put the feature in features/flows/{name}.feature. "
            f"Tag it with {GENERATED_TAG} and @{name}."
        )
    elif resource:
        tag = resource
        task = (
            f"Cover the '{resource}' resource of the PetStore API with new Behave tests.\n"
            f"Tag every new feature with {GENERATED_TAG} and @{resource}."
        )
    else:
        raise ValueError("Give a resource or a flow.")
    task += (
        f"\nFinish when `run_behave` with tags '{GENERATED_TAG} and @{tag}' passes, "
        "or when every remaining failure is explained by a recorded finding."
    )
    if extra_instructions:
        task += f"\n\nAdditional instructions from the QA engineer:\n{extra_instructions}"
    return task, tag


def generate_tests(resource: str | None, settings: AgentSettings, extra_instructions: str = "",
                   flow: str | None = None, name: str | None = None) -> AgentRun:
    task, tag = build_task(resource, flow, name, extra_instructions)
    toolbox = GeneratorToolbox(auto_approver if settings.auto_approve else console_approver)
    run = run_agent("test-generator", load_prompt("test_generator"), task, toolbox.tools(), settings)
    report = _write_findings(tag, toolbox, run)
    print(f"Generation report: {report}")
    return run
