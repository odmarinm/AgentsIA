# AgentsIA: Agentic AI for API Test Automation

AI agents that **generate**, **execute** and **analyze** API tests on top of a
Python + Behave + Allure framework for the public [Swagger PetStore](https://petstore.swagger.io) API.

The base framework (layers `features -> steps -> interactors -> requests`, validators with
per-field Allure sub-steps) comes from [PetStore](https://github.com/odmarinm/PetStore).
This repository adds an **agentic layer** built with the Claude API (Anthropic Python SDK, tool runner).

```
                  ┌───────────────────────────── ai_agents ─────────────────────────────┐
  QA engineer ──► │  Test Generation Agent              Failure Analysis Agent          │
  (approves       │   tools: get_api_spec                tools: list_failed_tests        │
   every write)   │          read/list project files            get_test_details        │
                  │          list_step_definitions              read_project_file       │
                  │          send_http_request  ◄─ real API ─►  send_http_request       │
                  │          write_project_file (guarded)       get_api_spec            │
                  │          run_behave ──┐                     submit_test_analysis    │
                  │          record_finding│                           │                │
                  └───────────────────────┼───────────────────────────┼────────────────┘
                                          ▼                           ▼
                     Behave + Allure framework  ──►  reports/allure-results  ──►  Allure report
                     (features, steps, src/)          (evidence)                  + AI analysis per failed test
```

## What the agents do

| Agent | Input | What it does on its own | Output |
|---|---|---|---|
| **Test Generation** (`generate`) | A resource: `pet`, `store`, `user` | Reads Swagger and the existing code, probes the real API, writes feature + steps + requests + interactor + validator + schema following the project architecture, runs its tests and fixes them until they pass (self-healing loop) | New tests tagged `@ai_generated`, a report with Swagger-vs-reality findings |
| **Failure Analysis** (`analyze`) | Allure results of the last run | Reads each failure with its HTTP evidence and the test code, reproduces calls against the API, classifies the failure | Diagnosis inside the Allure report (attachment + category + tag) and a Markdown triage report |

Failure categories: `PRODUCT_BUG`, `SPEC_MISMATCH`, `TEST_BUG`, `ENVIRONMENT`, `FLAKY`, `NEEDS_INVESTIGATION`.
Each becomes an Allure category (*Categories* tab).

## Safety and control (what makes it usable in a real team)

- **Human in the loop** by default: every file the agent wants to write is shown as a diff and needs approval.
  `--auto-approve` switches to autonomous mode.
- **Guardrails** (`ai_agents/tools/sandbox.py`): the agent can only write `.py/.feature/.json` files under
  `features/` and `src/`, cannot modify existing human-written files, cannot read `.env` or leave the project.
  Covered by unit tests.
- **No silent "green"**: the agent must not weaken assertions to make a test pass; contract violations are
  recorded as findings.
- **Cost control**: iteration cap (`AI_MAX_ITERATIONS`), prompt caching, compact tool outputs.
- **Auditability**: every run writes a trace (`reports/ai-agents/*-trace.md`) with each decision and tool call,
  plus token usage.

## Setup

Requirements: Python 3.11+, internet access. Optional: Java + Allure CLI for the HTML report.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env        # then set ANTHROPIC_API_KEY
```

`ANTHROPIC_API_KEY` is only needed for the agents (get one at https://platform.claude.com).
The test suite and the unit tests run without it.

## Run

```powershell
# Test suite only (no AI)
.\.venv\Scripts\behave                                   # default suite (excludes @known_issue)
.\.venv\Scripts\python -m ai_agents run --tags=@known_issue   # scenarios that expose real API defects

# Agents
.\.venv\Scripts\python -m ai_agents analyze              # triage the failures of the last run
.\.venv\Scripts\python -m ai_agents generate --resource store
.\.venv\Scripts\python -m ai_agents generate --resource store --auto-approve
.\.venv\Scripts\python -m ai_agents generate --name buy_pet --flow "Create a pet, place an order for it, check the order"
.\.venv\Scripts\python -m ai_agents pipeline --resource store   # generate -> run all -> analyze

# Unit tests of tools and guardrails (offline)
.\.venv\Scripts\python -m pytest

# Report
allure open reports/allure-report
```

Quick demo of the analyzer: run the `@known_issue` scenarios (they assert the Swagger contract,
which the real API breaks), then `analyze`, then open the Allure report.

## Configuration (.env)

| Variable | Default | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | | Claude API key |
| `AI_MODEL` | `claude-opus-5-5` | Model used by the agents (`claude-haiku-5-5` is much cheaper for practice) |
| `AI_EFFORT` | `high` | Reasoning effort: `low`, `medium`, `high`, `xhigh`, `max` |
| `AI_MAX_ITERATIONS` | `40` | Max turns per agent run |
| `AI_AUTO_APPROVE` | `false` | `true` = autonomous mode |

## Structure

```
ai_agents/
  agents/base.py              Agent loop (tool runner), trace, token usage, stop reasons
  agents/test_generator.py    Test Generation Agent + its tools
  agents/failure_analyzer.py  Failure Analysis Agent + its tools
  prompts/*.md                System prompts (role, rules, workflow of each agent)
  tools/                      Deterministic tools: sandbox, approval, spec, http, behave, allure
  spec/petstore_swagger.json  API contract
  cli.py                      python -m ai_agents ...
features/, src/               Behave + Allure framework (see PetStore)
tests/                        Unit tests of the tools and guardrails
docs/GUIA_PASO_A_PASO.md      Step-by-step guide (Spanish)
```
