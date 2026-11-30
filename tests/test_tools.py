"""Unit tests of the agents' tools: deterministic code, no AI and no network involved."""
import json

import pytest
from anthropic import beta_tool

from ai_agents.agents.failure_analyzer import AnalyzerToolbox
from ai_agents.agents.test_generator import GeneratorToolbox
from ai_agents.tools import allure_tools, behave_tools, spec_tools
from ai_agents.tools.approval import console_approver


# ---- spec_tools ------------------------------------------------------------------------
def test_spec_for_resource_returns_only_that_resource_and_its_models():
    spec = spec_tools.spec_for_resource("store")
    assert set(spec["paths"]) == {"/store/inventory", "/store/order", "/store/order/{orderId}"}
    assert set(spec["definitions"]) == {"Order"}


def test_spec_follows_nested_models():
    assert {"Pet", "Category", "Tag", "ApiResponse"} <= set(spec_tools.spec_for_resource("pet")["definitions"])


def test_unknown_resource_is_rejected():
    with pytest.raises(ValueError, match="Unknown resource"):
        spec_tools.spec_for_resource("orders")


# ---- behave_tools ----------------------------------------------------------------------
def test_behave_json_summary_keeps_only_the_signal(tmp_path):
    results = [
        {
            "name": "Store",
            "elements": [
                {"type": "scenario", "name": "ok", "status": "passed", "steps": [{"result": {"status": "passed"}}]},
                {
                    "type": "scenario",
                    "name": "broken",
                    "status": "failed",
                    "location": "features/store/x.feature:5",
                    "steps": [
                        {"keyword": "When", "name": "I place the order", "result": {"status": "passed"}},
                        {
                            "keyword": "Then",
                            "name": "the response status code should be 200",
                            "result": {"status": "failed", "error_message": ["Expected status 200,", "got 500"]},
                        },
                        {"keyword": "And", "name": "a step nobody wrote", "result": {"status": "undefined"}},
                    ],
                },
            ],
        }
    ]
    file = tmp_path / "behave.json"
    file.write_text(json.dumps(results), encoding="utf-8")

    summary = behave_tools.summarize_behave_json(file)

    assert summary["totals"] == {"passed": 1, "failed": 1}
    assert summary["failed_scenarios"] == [
        {
            "feature": "Store",
            "scenario": "broken",
            "location": "features/store/x.feature:5",
            "failed_step": "Then the response status code should be 200",
            "error": "Expected status 200,\ngot 500",
        }
    ]
    assert summary["undefined_steps"] == ["And a step nobody wrote"]


def test_step_definitions_are_listed_from_the_source():
    steps = behave_tools.list_step_definitions()
    assert "@then(the response status code should be {status_code:d})" in steps
    assert "features/steps/user_steps.py" in steps


# ---- allure_tools ----------------------------------------------------------------------
@pytest.fixture
def allure_results(tmp_path):
    (tmp_path / "resp-attachment.json").write_text('{"code": 200}', encoding="utf-8")
    failed = {
        "uuid": "t1",
        "name": "Update missing user",
        "fullName": "Errors: Update missing user",
        "status": "failed",
        "statusDetails": {"message": "Expected status 404, got 200", "trace": "..."},
        "labels": [{"name": "tag", "value": "known_issue"}],
        "steps": [
            {
                "name": "When I update",
                "status": "passed",
                "steps": [
                    {
                        "name": "PUT /user/x",
                        "status": "passed",
                        "attachments": [{"name": "Response 200", "source": "resp-attachment.json"}],
                    }
                ],
            }
        ],
    }
    passed = {"uuid": "t2", "name": "ok", "status": "passed", "labels": [], "steps": []}
    (tmp_path / "t1-result.json").write_text(json.dumps(failed), encoding="utf-8")
    (tmp_path / "t2-result.json").write_text(json.dumps(passed), encoding="utf-8")
    return tmp_path


def test_collect_failed_tests_includes_http_evidence(allure_results):
    failed = allure_tools.collect_failed_tests(allure_results)
    assert [t["test_id"] for t in failed] == ["t1"]
    assert failed[0]["tags"] == ["known_issue"]
    http_step = failed[0]["steps"][1]
    assert http_step["step"] == "  PUT /user/x"
    assert http_step["attachments"] == [{"name": "Response 200", "content": '{"code": 200}'}]


def test_annotate_result_writes_the_analysis_into_allure(allure_results):
    analysis = {
        "test_id": "t1",
        "category": "PRODUCT_BUG",
        "confidence": "high",
        "summary": "PUT on a missing user returns 200",
        "root_cause": "API does not validate existence",
        "evidence": "status 200",
        "recommended_action": "Dev team",
    }
    allure_tools.annotate_result(analysis, allure_results)
    allure_tools.write_categories(allure_results)

    result = json.loads((allure_results / "t1-result.json").read_text(encoding="utf-8"))
    assert result["statusDetails"]["message"].startswith("[AI: PRODUCT_BUG] PUT on a missing user returns 200")
    assert {"name": "tag", "value": "ai:product_bug"} in result["labels"]
    attachment = result["attachments"][0]
    assert attachment["name"] == "AI failure analysis"
    assert "API does not validate existence" in (allure_results / attachment["source"]).read_text(encoding="utf-8")

    categories = json.loads((allure_results / "categories.json").read_text(encoding="utf-8"))
    assert {c["name"] for c in categories} >= {"Product defects (AI)", "Flaky tests (AI)"}


# ---- tool definitions sent to the model ----------------------------------------------
def test_generator_tools_have_valid_schemas():
    names = {tool.name for tool in GeneratorToolbox(approver=lambda *a: True).tools()}
    assert names == {
        "get_api_spec", "list_project_files", "read_project_file", "list_step_definitions",
        "send_http_request", "write_project_file", "run_behave", "record_finding",
    }


def test_analyzer_category_is_an_enum_in_the_schema():
    tool = beta_tool(AnalyzerToolbox.__new__(AnalyzerToolbox).submit_test_analysis)
    schema = tool.to_dict()["input_schema"]
    assert "self" not in schema["properties"]
    assert set(schema["properties"]["category"]["enum"]) == set(allure_tools.CATEGORIES)


# ---- human in the loop -----------------------------------------------------------------
def test_rejected_write_does_not_touch_the_disk(tmp_path, monkeypatch):
    toolbox = GeneratorToolbox(approver=lambda path, old, new: False)
    target = "features/zz_should_not_exist.feature"
    message = toolbox.write_project_file(target, "Feature: x")
    assert "REJECTED" in message
    assert toolbox.written_files == []


def test_console_approver_denies_without_an_interactive_terminal(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert console_approver("features/x.feature", None, "Feature: x") is False


# ---- task sent to the generator ---------------------------------------------------------
def test_flow_task_names_the_flow_its_folder_and_its_tag():
    from ai_agents.agents.test_generator import build_task

    task, tag = build_task(flow="create a pet, order it, check the order", name="buy_pet")
    assert tag == "buy_pet"
    assert "create a pet, order it, check the order" in task
    assert "features/flows/buy_pet.feature" in task
    assert "'@ai_generated and @buy_pet'" in task


def test_flow_without_name_is_rejected():
    from ai_agents.agents.test_generator import build_task

    with pytest.raises(ValueError, match="short name"):
        build_task(flow="create a pet")
