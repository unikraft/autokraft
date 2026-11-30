# pylint: disable=missing-module-docstring,missing-function-docstring,missing-class-docstring
# pylint: disable=redefined-outer-name,unused-argument,protected-access,wrong-import-position
# pylint: disable=too-few-public-methods,import-error
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "utils"))

import load_llm  # noqa: E402
import setup_app_testing_config as sac  # noqa: E402

RUN_CONFIG = "RunMetadata:\n  Memory: 256\nTestingType: no-command\n"
LEFTOVER = "LLM generation failed. Please check the README content and try again."


class FakeLLMLoader:
    """Replaces LLMLoader: answers come from a queue, an Exception item is raised."""

    answers = []
    calls = 0

    def __init__(self):
        self.model_provider = "fakeprov"
        self.model_name = "fake-model"

    def get_model(self):
        return self

    def invoke(self, prompt):
        type(self).calls += 1
        answer = type(self).answers.pop(0)
        if isinstance(answer, Exception):
            raise answer

        class Response:
            content = answer

        return Response()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A catalog app in tmp_path, cwd set to tmp_path, FakeLLMLoader installed."""
    app = tmp_path / "catalog" / "library" / "app" / "1.0"
    app.mkdir(parents=True)
    (app / "README.md").write_text("# app\n")
    monkeypatch.chdir(tmp_path)
    FakeLLMLoader.answers = []
    FakeLLMLoader.calls = 0
    monkeypatch.setattr(sac, "LLMLoader", FakeLLMLoader)
    target = tmp_path / "test-app-config" / "catalog" / "library" / "app" / "1.0"
    return app, target


def test_llm_error_raises(env):
    FakeLLMLoader.answers = [RuntimeError("boom")]
    with pytest.raises(sac.RunConfigGenerationError, match="fakeprov/fake-model.*boom"):
        sac.TestAppConfig()._generate_run_config("readme", Path("library/app/1.0"))


def test_empty_answer_raises(env):
    for answer in ("", "  \n\t"):
        FakeLLMLoader.answers = [answer]
        with pytest.raises(sac.RunConfigGenerationError):
            sac.TestAppConfig().setup_config(str(env[0]))
    assert not env[1].exists()
    assert not env[1].parents[3].exists()


def test_success_writes_both_files(env):
    app, target = env
    FakeLLMLoader.answers = [RUN_CONFIG.rstrip("\n")]
    sac.TestAppConfig().setup_config(str(app))
    assert (target / "RunConfig.yaml").read_text() == RUN_CONFIG
    assert (target / "BuildConfig.yaml").read_text() == "th_time: 300\n"


def test_failure_writes_nothing(env):
    app, target = env
    FakeLLMLoader.answers = [RuntimeError("boom")]
    with pytest.raises(sac.RunConfigGenerationError):
        sac.TestAppConfig().setup_config(str(app))
    assert not target.exists()
    assert not target.parents[3].exists()


def test_cli_failure_exits_1(env, caplog):
    app, target = env
    FakeLLMLoader.answers = [RuntimeError("boom")]
    with caplog.at_level(logging.INFO):
        assert sac.cli([str(app)]) == 1
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "boom" in errors[0].getMessage()
    assert not target.exists()


def test_cli_missing_key_exits_1(env, monkeypatch, caplog):
    app, target = env
    monkeypatch.setattr(sac, "LLMLoader", load_llm.LLMLoader)
    monkeypatch.setattr(load_llm, "load_dotenv", lambda *a, **k: False)
    for name in ("GROQ_API_KEY", "AUTOKRAFT_LLM_PROVIDER", "AUTOKRAFT_LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    with caplog.at_level(logging.INFO):
        assert sac.cli([str(app)]) == 1
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "GROQ_API_KEY" in errors[0].getMessage()
    assert not target.exists()


def test_cli_success_returns_0(env):
    FakeLLMLoader.answers = [RUN_CONFIG]
    assert sac.cli([str(env[0])]) == 0
    assert (env[1] / "RunConfig.yaml").read_text() == RUN_CONFIG


def test_valid_file_is_kept(env):
    app, target = env
    target.mkdir(parents=True)
    (target / "RunConfig.yaml").write_text("a: 1\n")
    assert sac.cli([str(app)]) == 0
    assert FakeLLMLoader.calls == 0
    assert (target / "RunConfig.yaml").read_text() == "a: 1\n"


def test_leftover_file_is_regenerated(env, caplog):
    app, target = env
    target.mkdir(parents=True)
    leftover = target / "RunConfig.yaml"
    leftover.write_text(LEFTOVER)
    FakeLLMLoader.answers = [RUN_CONFIG]
    with caplog.at_level(logging.INFO):
        assert sac.cli([str(app)]) == 0
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any(str(leftover) in r.getMessage() for r in warnings)
    assert leftover.read_text() == RUN_CONFIG


@pytest.mark.parametrize("content", ["", "a: [\n", "- a\n", b"\xff\xfe"])
def test_non_mapping_file_is_regenerated(env, caplog, content):
    app, target = env
    target.mkdir(parents=True)
    existing = target / "RunConfig.yaml"
    if isinstance(content, bytes):
        existing.write_bytes(content)
    else:
        existing.write_text(content)
    FakeLLMLoader.answers = [RUN_CONFIG]
    with caplog.at_level(logging.INFO):
        assert sac.cli([str(app)]) == 0
    assert FakeLLMLoader.calls == 1
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any(str(existing) in r.getMessage() for r in warnings)
    assert existing.read_text() == RUN_CONFIG


def test_cli_usage_exits_1(capsys):
    assert sac.cli([]) == 1
    assert "Usage" in capsys.readouterr().out


def test_failed_regeneration_keeps_leftover(env):
    app, target = env
    target.mkdir(parents=True)
    leftover = target / "RunConfig.yaml"
    leftover.write_text(LEFTOVER)
    FakeLLMLoader.answers = [RuntimeError("boom")]
    assert sac.cli([str(app)]) == 1
    assert leftover.read_text() == LEFTOVER
