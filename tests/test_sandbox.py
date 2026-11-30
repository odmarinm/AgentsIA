"""The guardrails are what make it safe to let an agent act on its own: test them like any other code."""
import pytest

from ai_agents.tools.sandbox import GuardrailError, check_readable, check_writable


@pytest.mark.parametrize("path", ["../outside.txt", "../../Windows/system.ini", "features/../../x.py"])
def test_paths_outside_the_project_are_rejected(path):
    with pytest.raises(GuardrailError, match="outside the project"):
        check_readable(path)


@pytest.mark.parametrize("path", [".env", ".git/config", ".venv/pyvenv.cfg"])
def test_secrets_and_internal_folders_cannot_be_read(path):
    with pytest.raises(GuardrailError, match="not allowed"):
        check_readable(path)


def test_project_files_can_be_read():
    assert check_readable("src/requests/base_client.py").is_file()


def test_new_files_under_features_and_src_can_be_written():
    check_writable("features/store/place_order.feature", created_by_agent=set())
    check_writable("src/requests/store_requests.py", created_by_agent=set())


@pytest.mark.parametrize("path", ["behave.ini", "ai_agents/cli.py", "tests/test_x.py", "README.md"])
def test_writing_outside_features_and_src_is_rejected(path):
    with pytest.raises(GuardrailError, match="only allowed under"):
        check_writable(path, created_by_agent=set())


def test_disallowed_file_types_are_rejected():
    with pytest.raises(GuardrailError, match="not allowed"):
        check_writable("src/run.sh", created_by_agent=set())


def test_existing_human_written_files_are_read_only():
    with pytest.raises(GuardrailError, match="read-only"):
        check_writable("src/requests/base_client.py", created_by_agent=set())


def test_allowlisted_existing_files_are_editable():
    check_writable("src/enums/endpoint.py", created_by_agent=set())


def test_files_created_by_the_agent_stay_editable():
    check_writable("src/requests/base_client.py", created_by_agent={"src/requests/base_client.py"})
