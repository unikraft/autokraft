# pylint: disable=missing-module-docstring,missing-function-docstring,redefined-outer-name
# pylint: disable=unused-argument,wrong-import-position,import-error
import sys
from pathlib import Path

import dotenv
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "utils"))

import load_llm  # noqa: E402

VARIABLES = (
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "AUTOKRAFT_LLM_PROVIDER",
    "AUTOKRAFT_LLM_MODEL",
)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """
    Start without LLM variables and read .env from tmp_path, never the real one.
    """
    for name in VARIABLES:
        # setenv then delenv: monkeypatch restores the original state at teardown even for
        # values that load_dotenv writes later.
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    monkeypatch.setattr(
        load_llm, "load_dotenv", lambda *a, **kw: dotenv.load_dotenv(tmp_path / ".env", **kw)
    )
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    return tmp_path


def test_defaults_without_configuration():
    loader = load_llm.LLMLoader()
    assert loader.model_provider == "groq"
    assert loader.model_name == "openai/gpt-oss-120b"


def test_model_from_environment(monkeypatch):
    monkeypatch.setenv("AUTOKRAFT_LLM_MODEL", "openai/gpt-oss-20b")
    assert load_llm.LLMLoader().model_name == "openai/gpt-oss-20b"


def test_empty_model_uses_default(monkeypatch):
    monkeypatch.setenv("AUTOKRAFT_LLM_MODEL", "")
    assert load_llm.LLMLoader().model_name == load_llm.DEFAULT_MODEL


def test_blank_model_uses_default(monkeypatch):
    monkeypatch.setenv("AUTOKRAFT_LLM_MODEL", "   ")
    monkeypatch.setenv("AUTOKRAFT_LLM_PROVIDER", "   ")
    loader = load_llm.LLMLoader()
    assert loader.model_name == load_llm.DEFAULT_MODEL
    assert loader.model_provider == load_llm.DEFAULT_PROVIDER


def test_provider_is_stripped_and_lowercased(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("AUTOKRAFT_LLM_PROVIDER", " OpenAI ")
    assert load_llm.LLMLoader().model_provider == "openai"


def test_model_from_dotenv(isolated):
    (isolated / ".env").write_text("AUTOKRAFT_LLM_MODEL=model-a\n")
    assert load_llm.LLMLoader().model_name == "model-a"


def test_environment_wins_over_dotenv(isolated, monkeypatch):
    (isolated / ".env").write_text("AUTOKRAFT_LLM_MODEL=model-a\n")
    monkeypatch.setenv("AUTOKRAFT_LLM_MODEL", "model-b")
    assert load_llm.LLMLoader().model_name == "model-b"


def test_explicit_model_wins(monkeypatch):
    monkeypatch.setenv("AUTOKRAFT_LLM_MODEL", "model-b")
    assert load_llm.LLMLoader(model_name="model-c").model_name == "model-c"


def test_openai_without_key_names_variable(monkeypatch):
    monkeypatch.setenv("AUTOKRAFT_LLM_PROVIDER", "openai")
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        load_llm.LLMLoader()


def test_groq_without_key_names_variable(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        load_llm.LLMLoader()
