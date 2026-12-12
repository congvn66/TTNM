"""Offline launcher must isolate credentials and runtime without mutating the caller."""

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "local_demo_launcher",
    Path(__file__).resolve().parents[4] / "scripts/start_local_demo.py",
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_local_profile_removes_inherited_cloud_keys_and_overrides_public_api(
    monkeypatch,
):
    monkeypatch.setenv("DATABASE_URL", "postgresql://private.example/db")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "test-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "test-provider-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-provider-key")
    monkeypatch.setenv("PERSISTENCE_BACKEND", "postgres")
    monkeypatch.setenv("VITE_API_URL", "https://production.example")
    result = module.demo_environment()
    assert (
        result["PERSISTENCE_BACKEND"] == "json" and result["STORAGE_BACKEND"] == "local"
    )
    assert result["AUTH_REQUIRED"] == "false" and result["ASYNC_ANSWER_JOBS"] == "false"
    assert result["VITE_API_URL"] == "http://127.0.0.1:8000"
    assert not any(
        k in result
        for k in [
            "DATABASE_URL",
            "R2_SECRET_ACCESS_KEY",
            "GEMINI_API_KEY",
            "OPENROUTER_API_KEY",
        ]
    )
    import os

    assert os.environ["PERSISTENCE_BACKEND"] == "postgres"  # caller untouched
    assert Path(result["SOURCELENS_RUNTIME_ROOT"]) == module.ROOT / "runtime/local-demo"


def test_local_profile_never_selects_external_ai_or_heavy_extraction():
    result = module.demo_environment()
    assert result["REPORT_QA_PLANNER_MODE"] == "none"
    assert result["REPORT_QA_AI_MODE"] == "deterministic"
    assert result["PDF_EXTRACTION_BACKEND"] == "legacy"
    assert result["DIRECT_UPLOAD_ENABLED"] == "false"
