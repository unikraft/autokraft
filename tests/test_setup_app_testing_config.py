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

RUN_CONFIG = (
    "RunMetadata:\n  Memory: 256\n  ExposedPort: 0\n  PublicPort: 0\n"
    "TestingType: no-command\nExpectedOutput: [Hello]\n"
)
BAD_CONFIG = RUN_CONFIG.replace("256", "0")
LEFTOVER = "LLM generation failed. Please check the README content and try again."


class FakeLLMLoader:
    """Replaces LLMLoader: answers come from a queue, an Exception item is raised."""

    answers = []
    calls = 0
    prompts = []

    def __init__(self):
        self.model_provider = "fakeprov"
        self.model_name = "fake-model"

    def get_model(self):
        return self

    def invoke(self, prompt):
        type(self).calls += 1
        type(self).prompts.append(prompt)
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
    FakeLLMLoader.prompts = []
    monkeypatch.setattr(sac, "LLMLoader", FakeLLMLoader)
    target = tmp_path / "test-app-config" / "catalog" / "library" / "app" / "1.0"
    return app, target


def test_llm_error_raises(env):
    FakeLLMLoader.answers = [RuntimeError("boom")]
    with pytest.raises(sac.RunConfigGenerationError, match="fakeprov/fake-model.*boom") as exc:
        sac.TestAppConfig()._generate_run_config("readme", Path("library/app/1.0"))
    assert "generate it locally" not in str(exc.value)


def test_empty_answer_raises(env):
    for answer in ("", "  \n\t"):
        FakeLLMLoader.answers = [answer, answer]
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
    assert len(errors) == 1
    message = errors[0].getMessage()
    for expected in (
        "library/app/1.0",
        "test-app-config/",
        "generate it locally with -g and commit it",
        "GROQ_API_KEY",
    ):
        assert expected in message
    assert not target.exists()
    assert not target.parents[3].exists()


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


def test_fenced_valid_answer_saved_clean(env):
    FakeLLMLoader.answers = [f"```yaml\n{RUN_CONFIG}```"]
    assert sac.cli([str(env[0])]) == 0
    assert (env[1] / "RunConfig.yaml").read_text() == RUN_CONFIG
    assert FakeLLMLoader.calls == 1


def test_memory_unit_is_saved_as_integer(env):
    FakeLLMLoader.answers = [RUN_CONFIG.replace("256", "256M")]
    assert sac.cli([str(env[0])]) == 0
    assert (env[1] / "RunConfig.yaml").read_text() == RUN_CONFIG
    assert FakeLLMLoader.calls == 1


def test_invalid_then_valid_is_saved(env, caplog):
    FakeLLMLoader.answers = [BAD_CONFIG, RUN_CONFIG]
    with caplog.at_level(logging.INFO):
        assert sac.cli([str(env[0])]) == 0
    assert (env[1] / "RunConfig.yaml").read_text() == RUN_CONFIG
    assert FakeLLMLoader.calls == 2
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_empty_then_valid_is_saved(env):
    FakeLLMLoader.answers = ["", RUN_CONFIG]
    assert sac.cli([str(env[0])]) == 0
    assert (env[1] / "RunConfig.yaml").read_text() == RUN_CONFIG
    assert FakeLLMLoader.calls == 2


def test_second_prompt_has_errors(env):
    FakeLLMLoader.answers = [BAD_CONFIG, RUN_CONFIG]
    assert sac.cli([str(env[0])]) == 0
    first, second = FakeLLMLoader.prompts[0], FakeLLMLoader.prompts[1]
    assert "RunMetadata.Memory" not in first
    assert second.startswith(first) and "RunMetadata.Memory" in second


def test_invalid_twice_exits_1_writes_nothing(env, caplog):
    app, target = env
    FakeLLMLoader.answers = [BAD_CONFIG, RUN_CONFIG.replace("256", "-1")]
    with caplog.at_level(logging.INFO):
        assert sac.cli([str(app)]) == 1
    assert FakeLLMLoader.calls == 2
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    expected = "RunMetadata.Memory must be an integer between 1 and 32768, got -1"
    assert expected in errors[0].getMessage()
    assert "generate it locally" not in errors[0].getMessage()
    assert not target.exists()
    assert not target.parents[3].exists()


def test_llm_error_not_retried(env):
    FakeLLMLoader.answers = [RuntimeError("boom"), RUN_CONFIG]
    assert sac.cli([str(env[0])]) == 1
    assert FakeLLMLoader.calls == 1


def test_existing_invalid_mapping_kept_with_warning(env, caplog):
    app, target = env
    target.mkdir(parents=True)
    existing = target / "RunConfig.yaml"
    existing.write_text("Memory: 1024\n")
    with caplog.at_level(logging.INFO):
        assert sac.cli([str(app)]) == 0
    assert FakeLLMLoader.calls == 0
    assert existing.read_text() == "Memory: 1024\n"
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(str(existing) in w and "RunMetadata" in w for w in warnings)


def test_prompt_asks_for_quoted_output(env):
    FakeLLMLoader.answers = [RUN_CONFIG]
    assert sac.cli([str(env[0])]) == 0
    assert "Quote every ExpectedOutput item as a string" in FakeLLMLoader.prompts[0]
