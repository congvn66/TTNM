"""Local startup preserves full account/job persistence and isolates cloud storage."""

import importlib.util
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[4]
SPEC = importlib.util.spec_from_file_location("sourcelens_start", ROOT / "start.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


def test_old_cloud_config_is_never_used_for_local_database(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "DATABASE_URL=postgresql://cloud.example/db\nSTORAGE_BACKEND=r2\nGEMINI_API_KEY=secret-from-file\nGEMINI_MODEL=model-from-file\n",
        encoding="utf8",
    )
    (tmp_path / ".env.local").write_text(
        "GEMINI_API_KEY=\nLOCAL_DATABASE_PORT=5544\n", encoding="utf8"
    )
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("LOCAL_DATABASE_PORT", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://remote.example/prod")
    monkeypatch.setenv("STORAGE_BACKEND", "r2")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "old-secret")
    options = launcher.local_options(tmp_path)
    env = launcher.environment(options, "local-password")
    assert (
        env["DATABASE_URL"]
        == "postgresql://sourcelens:local-password@127.0.0.1:5544/sourcelens"
    )
    assert env["PERSISTENCE_BACKEND"] == "postgres"
    assert env["STORAGE_BACKEND"] == "local"
    assert env["AUTH_REQUIRED"] == env["ASYNC_ANSWER_JOBS"] == "true"
    assert env["GEMINI_API_KEY"] == "secret-from-file"
    assert env["GEMINI_MODEL"] == "model-from-file"
    assert not any(k.startswith("R2_") for k in env)
    assert "DATABASE_URL" not in options


def test_offline_keeps_accounts_and_jobs_but_removes_all_provider_keys():
    env = launcher.environment(
        {"GEMINI_API_KEY": "secret", "REPORT_QA_AI_MODE": "gemini"},
        "password",
        offline=True,
    )
    assert env["REPORT_QA_AI_MODE"] == "deterministic"
    assert env["REPORT_QA_PLANNER_MODE"] == "none"
    assert env["REPORT_QA_ASSISTANT_MODE"] == "legacy"
    assert env["GEMINI_API_KEY"] == ""
    assert env["AUTH_REQUIRED"] == "true"
    assert env["ASYNC_ANSWER_JOBS"] == "true"


def test_default_provider_endpoints_and_same_origin_proxy_are_usable():
    env = launcher.environment(
        {"GEMINI_API_KEY": "secret", "LOCAL_API_PORT": "8101"}, "password"
    )
    assert env["GEMINI_MODEL"] and env["GEMINI_API_BASE_URL"].startswith("https://")
    assert env["VITE_API_URL"] == ""
    assert env["VITE_BACKEND_TARGET"] == "http://127.0.0.1:8101"


@pytest.mark.parametrize("value", ["0", "-1", "abc", "65536", "22"])
def test_invalid_ports_are_rejected_before_start(value):
    with pytest.raises(launcher.StartupError):
        launcher.environment({"LOCAL_API_PORT": value}, "password")


def test_duplicate_ports_are_rejected():
    with pytest.raises(launcher.StartupError):
        launcher.environment({"LOCAL_WEB_PORT": "8000"}, "password")


def test_dotenv_preserves_utf8_quotes_and_ignores_comments(tmp_path):
    p = tmp_path / "config"
    p.write_text(
        '\ufeff# config\nGEMINI_MODEL="model-a"\nGEMINI_API_KEY=abc # comment\nLABEL="Tài liệu"\n',
        encoding="utf8",
    )
    assert launcher.dotenv(p) == {
        "GEMINI_MODEL": "model-a",
        "GEMINI_API_KEY": "abc",
        "LABEL": "Tài liệu",
    }


def test_only_one_launcher_can_hold_the_local_runtime_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "RUNTIME", tmp_path)
    with launcher.InstanceLock():
        with pytest.raises(launcher.StartupError, match="already running"):
            with launcher.InstanceLock():
                pass
    with launcher.InstanceLock():
        pass


def test_check_is_read_only_and_redacts_credentials(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "RUNTIME", tmp_path / "not-created")
    monkeypatch.setattr(
        launcher, "local_options", lambda: {"GEMINI_API_KEY": "never-print-this"}
    )
    assert launcher.main(["--check"]) == 0
    text = capsys.readouterr().out
    assert "never-print-this" not in text and "DATABASE_URL" not in text
    assert json.loads(text)["PERSISTENCE_BACKEND"] == "postgres"
    assert not (tmp_path / "not-created").exists()


def test_stop_requests_graceful_shutdown_without_removing_data(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "RUNTIME", tmp_path)
    (tmp_path / "app.json").write_text("{}")
    original = tmp_path / "document.pdf"
    original.write_bytes(b"original")
    assert launcher.main(["stop"]) == 0
    assert (tmp_path / "stop.request").exists()
    assert original.read_bytes() == b"original"
