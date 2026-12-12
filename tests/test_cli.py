import subprocess
import sys
from unittest.mock import Mock

import pytest
from loguru import logger
from typer.testing import CliRunner

from cvm_funds import cli


@pytest.fixture
def cli_logs(monkeypatch):
    """Capture logs without binding the global logger to CliRunner's temporary stderr."""
    monkeypatch.setattr(cli, "configure_logging", lambda verbose: None)
    messages = []
    sink = logger.add(messages.append)
    try:
        yield messages
    finally:
        logger.remove(sink)


@pytest.mark.parametrize("pipeline_failed", [False, True])
def test_slack_failure_preserves_pipeline_outcome(
    pipeline_failed, local_env, monkeypatch, requests_mock, cli_logs
):
    webhook = "https://example.invalid/webhook/private-test-token"
    monkeypatch.setenv("NOTIFY__WEBHOOK_URL", webhook)
    monkeypatch.setenv("NOTIFY__NOTIFY_ON_SUCCESS", "true")
    endpoint = requests_mock.post(webhook, status_code=404)
    error = (
        cli.MonthlyLoadError("Failed months: 202611 (BadZipFile)")
        if pipeline_failed
        else None
    )
    monkeypatch.setattr(cli, "run_informe_diario", Mock(side_effect=error))
    result = CliRunner().invoke(cli.app, [])
    assert result.exit_code == int(pipeline_failed)
    assert result.exception is error
    assert endpoint.call_count == 1
    if pipeline_failed:
        assert "202611 (BadZipFile)" in endpoint.last_request.json()["text"]
    output = result.output + "".join(cli_logs)
    assert "Slack notification failed (HTTPError)" in output
    assert "private-test-token" not in output


def test_help_runs_without_config(tmp_path):
    """Import the CLI in a clean process so eager settings validation breaks the test."""
    result = subprocess.run(
        [sys.executable, "-m", "cvm_funds.cli", "--help"],
        check=False,
        cwd=tmp_path,
        env={"DB__PORT": "invalid-config", "NO_COLOR": "1"},
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--from-date" in result.stdout


def test_cli_passes_one_settings_instance_to_pipeline(
    local_settings, monkeypatch, cli_logs
):
    settings_factory = Mock(return_value=local_settings)
    pipeline = Mock()
    monkeypatch.setattr(cli, "Settings", settings_factory)
    monkeypatch.setattr(cli, "run_informe_diario", pipeline)

    result = CliRunner().invoke(cli.app, ["--from-date", "202611"])

    assert result.exit_code == 0
    settings_factory.assert_called_once_with()
    pipeline.assert_called_once_with("202611", None, local_settings)


def test_empty_environment_override_disables_slack(
    local_env, tmp_path, monkeypatch, requests_mock, cli_logs
):
    (tmp_path / ".env").write_text("NOTIFY__WEBHOOK_URL=https://example.invalid/test\n")
    monkeypatch.setenv("NOTIFY__WEBHOOK_URL", "")
    monkeypatch.setenv("NOTIFY__NOTIFY_ON_SUCCESS", "true")
    monkeypatch.setattr(cli, "run_informe_diario", Mock())

    result = CliRunner().invoke(cli.app, [])

    assert result.exit_code == 0
    assert not requests_mock.called


def test_invalid_settings_hide_password(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "cvm_funds.cli"],
        check=False,
        cwd=tmp_path,
        env={"DB__PASSWORD": "private-test-password"},
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0
    assert "db.name" in result.stderr
    assert "private-test-password" not in result.stderr + result.stdout
