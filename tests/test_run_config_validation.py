# pylint: disable=missing-module-docstring,missing-function-docstring,wrong-import-position
# pylint: disable=import-error,redefined-outer-name
import copy
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "utils"))

import run_config_validation as rcv  # noqa: E402

VALID = {
    "RunMetadata": {"Memory": 256, "Networking": True, "ExposedPort": 80, "PublicPort": 8080},
    "TestingType": "curl",
    "ListOfCommands": ["curl localhost:8080"],
    "ExpectedOutput": ["Welcome to nginx!"],
}
VALID_TEXT = yaml.safe_dump(VALID)


def make(**meta):
    """VALID with RunMetadata keys replaced; a None value removes the key."""
    data = copy.deepcopy(VALID)
    for key, value in meta.items():
        if value is None:
            data["RunMetadata"].pop(key, None)
        else:
            data["RunMetadata"][key] = value
    return data


def top(**fields):
    """VALID with top-level keys replaced; a None value removes the key."""
    data = copy.deepcopy(VALID)
    for key, value in fields.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    return data


def test_valid_config():
    assert rcv.validate_run_config(VALID) == []


def test_missing_run_metadata():
    errors = rcv.validate_run_config({"Memory": 256, **top(RunMetadata=None)})
    assert len(errors) == 1 and "RunMetadata" in errors[0]


@pytest.mark.parametrize("memory", [None, 0, -1, "256M"])
def test_memory_invalid(memory):
    errors = rcv.validate_run_config(make(Memory=memory))
    assert any("RunMetadata.Memory" in e for e in errors)


def test_networking_not_boolean():
    errors = rcv.validate_run_config(make(Networking="yes"))
    assert any("RunMetadata.Networking" in e for e in errors)


def test_only_one_port():
    errors = rcv.validate_run_config(make(PublicPort=None, Networking=False))
    assert any("ExposedPort" in e and "PublicPort" in e for e in errors)


@pytest.mark.parametrize("networking", [False, True, None])
def test_ports_required(networking):
    data = make(ExposedPort=None, PublicPort=None, Networking=networking)
    errors = rcv.validate_run_config(data)
    assert any("ExposedPort" in e and "PublicPort" in e and "required" in e for e in errors)


def test_missing_ports_reported_once():
    errors = rcv.validate_run_config(make(ExposedPort=None, PublicPort=None))
    assert len(errors) == 1


def test_zero_ports_without_networking():
    data = make(ExposedPort=0, PublicPort=0, Networking=False)
    assert rcv.validate_run_config(data) == []


def test_negative_port():
    errors = rcv.validate_run_config(make(ExposedPort=-1))
    assert any("RunMetadata.ExposedPort" in e for e in errors)


def test_port_above_65535():
    errors = rcv.validate_run_config(make(PublicPort=70000))
    assert any("RunMetadata.PublicPort" in e and "65535" in e for e in errors)


def test_networking_without_public_port():
    errors = rcv.validate_run_config(make(ExposedPort=None, PublicPort=None))
    assert any("RunMetadata.PublicPort" in e for e in errors)
    errors = rcv.validate_run_config(make(PublicPort=0))
    assert any("RunMetadata.PublicPort" in e for e in errors)


@pytest.mark.parametrize("value", ["http", None])
def test_unknown_testing_type(value):
    errors = rcv.validate_run_config(top(TestingType=value))
    assert any("TestingType" in e for e in errors)


@pytest.mark.parametrize("commands", [None, []])
def test_curl_without_commands(commands):
    errors = rcv.validate_run_config(top(ListOfCommands=commands))
    assert any("ListOfCommands" in e for e in errors)


def test_no_command_without_commands():
    data = top(TestingType="no-command", ListOfCommands=None)
    assert not any("ListOfCommands" in e for e in rcv.validate_run_config(data))


def test_expected_output_with_mapping():
    errors = rcv.validate_run_config(top(ExpectedOutput=[{"Content-Type": "application/json"}]))
    assert any("ExpectedOutput" in e for e in errors)


@pytest.mark.parametrize("value", [None, []])
def test_empty_expected_output(value):
    errors = rcv.validate_run_config(top(ExpectedOutput=value))
    assert any("ExpectedOutput" in e for e in errors)


def test_numeric_expected_output():
    assert rcv.validate_run_config(top(ExpectedOutput=[200, "OK"])) == []


def test_boolean_expected_output():
    errors = rcv.validate_run_config(top(ExpectedOutput=[True]))
    assert any("ExpectedOutput" in e and "quote" in e for e in errors)


@pytest.mark.parametrize("item", ["", "  "])
def test_empty_string_expected_output(item):
    errors = rcv.validate_run_config(top(ExpectedOutput=[item]))
    assert any("ExpectedOutput" in e for e in errors)


def test_unknown_top_level_key():
    assert rcv.validate_run_config(top(Notes="manual check")) == []


def test_zero_boot_time():
    errors = rcv.validate_run_config(top(UnikernelBootupTime=0))
    assert any("UnikernelBootupTime" in e for e in errors)


def test_boot_time_absent():
    data = top(UnikernelBootupTime=5)
    assert rcv.validate_run_config(data) == []
    del data["UnikernelBootupTime"]
    assert rcv.validate_run_config(data) == []


def test_bool_memory():
    errors = rcv.validate_run_config(make(Memory=True))
    assert any("RunMetadata.Memory" in e for e in errors)


def test_float_port():
    errors = rcv.validate_run_config(make(PublicPort=8080.0))
    assert any("RunMetadata.PublicPort" in e for e in errors)


def test_broken_yaml():
    data, errors = rcv.parse_run_config("RunMetadata: [")
    assert data is None
    assert len(errors) == 1 and "cannot parse YAML" in errors[0]


def test_top_level_not_mapping():
    text = "LLM generation failed. Please check the README content and try again."
    data, errors = rcv.parse_run_config(text)
    assert data is None
    assert len(errors) == 1 and "top level must be a mapping" in errors[0]


def test_clean_code_fence():
    text = f"Here you go:\n```yaml\n{VALID_TEXT}```\nHope it helps."
    cleaned = rcv.clean_llm_output(text)
    assert rcv.parse_run_config(cleaned) == (VALID, [])


def test_clean_think_block():
    cleaned = rcv.clean_llm_output(f"<think>reasoning\nmore</think>\n{VALID_TEXT}")
    assert "think" not in cleaned
    assert rcv.parse_run_config(cleaned) == (VALID, [])


def test_clean_prose_around_yaml():
    text = f"Here is the file:\n{VALID_TEXT}\nLet me know if you need changes."
    cleaned = rcv.clean_llm_output(text)
    assert "Here is" not in cleaned and "Let me know" not in cleaned
    assert rcv.parse_run_config(cleaned) == (VALID, [])


def test_clean_plain_yaml_unchanged():
    assert rcv.clean_llm_output(f"\n{VALID_TEXT}\n\n") == VALID_TEXT.strip()


def test_clean_keeps_closing_bracket():
    text = (
        "Intro\nRunMetadata:\n  Memory: 256\n  ExposedPort: 0\n  PublicPort: 0\n"
        'TestingType: no-command\nExpectedOutput: [\n  "a",\n]'
    )
    cleaned = rcv.clean_llm_output(text)
    assert cleaned.endswith("]")
    assert rcv.parse_run_config(cleaned)[1] == []


def test_clean_keeps_trailing_comment():
    text = (
        "RunMetadata:\n  Memory: 256\n  ExposedPort: 0\n  PublicPort: 0\n"
        "TestingType: no-command\nExpectedOutput: [a]\n# done"
    )
    cleaned = rcv.clean_llm_output(text)
    assert cleaned.endswith("# done")
    assert rcv.parse_run_config(cleaned)[1] == []


def test_clean_unclosed_think():
    # Everything after an unclosed <think> is dropped, so validation reports an error.
    cleaned = rcv.clean_llm_output(f"<think>reasoning\n{VALID_TEXT}")
    assert cleaned == ""
    data, errors = rcv.parse_run_config(cleaned)
    assert data is None and errors


def test_clean_unclosed_fence():
    cleaned = rcv.clean_llm_output(f"Here:\n```yaml\n{VALID_TEXT}")
    assert rcv.parse_run_config(cleaned) == (VALID, [])


def test_clean_trailing_key_like_prose_is_kept():
    # Limit: prose that looks like "key: value" cannot be told from YAML.
    cleaned = rcv.clean_llm_output(f"{VALID_TEXT}Note: check the port")
    assert cleaned.endswith("Note: check the port")
    data, errors = rcv.parse_run_config(cleaned)
    assert errors == [] and data["Note"] == "check the port"


def test_clean_two_fenced_blocks():
    text = f"Run:\n```sh\ncurl localhost\n```\nConfig:\n```yaml\n{VALID_TEXT}```\n"
    assert rcv.parse_run_config(rcv.clean_llm_output(text)) == (VALID, [])


def test_clean_fence_inside_block_scalar():
    text = (
        "RunMetadata:\n  Memory: 256\n  ExposedPort: 0\n  PublicPort: 0\n"
        "TestingType: no-command\n"
        "ExpectedOutput:\n  - |\n    a\n    ```\n    b\n"
    )
    cleaned = rcv.clean_llm_output(text)
    assert cleaned == text.strip()
    data, errors = rcv.parse_run_config(cleaned)
    assert errors == [] and data["ExpectedOutput"] == ["a\n```\nb"]


@pytest.mark.parametrize("item", ["", "  "])
def test_empty_command(item):
    errors = rcv.validate_run_config(top(ListOfCommands=[item]))
    assert any("ListOfCommands" in e for e in errors)


@pytest.mark.parametrize(
    "text, expected",
    [
        (VALID_TEXT + "TestingType: curl\n", ["duplicate key", "TestingType"]),
        (
            VALID_TEXT.replace("  Memory: 256\n", "  Memory: 256\n  Memory: 512\n"),
            ["duplicate key", "Memory", "line 8"],
        ),
        (
            "RunMetadata: {Memory: 256, Memory: 512, ExposedPort: 0, PublicPort: 0}\n"
            "TestingType: no-command\nExpectedOutput: [a]\n",
            ["duplicate key", "Memory"],
        ),
    ],
    ids=["top-level", "block", "flow"],
)
def test_duplicate_key(text, expected):
    data, errors = rcv.parse_run_config(text)
    assert data is None
    assert len(errors) == 1 and all(part in errors[0] for part in expected)


def test_merge_key_override_is_not_duplicate():
    text = VALID_TEXT + "Base: &base {a: 1}\nExtra: {<<: *base, a: 2}\n"
    assert rcv.parse_run_config(text)[1] == []


def test_memory_limit():
    assert rcv.validate_run_config(make(Memory=32768)) == []
    for memory in (32769, 100000000):
        errors = rcv.validate_run_config(make(Memory=memory))
        assert any("RunMetadata.Memory" in e and "32768" in e for e in errors)


@pytest.mark.parametrize(
    "text",
    [
        "\ufeff\ufeff" + VALID_TEXT,
        "\n\ufeff" + VALID_TEXT,
        f"```yaml\n\ufeff{VALID_TEXT}```\n",
    ],
    ids=["two-at-start", "after-newline", "after-fence"],
)
def test_clean_removes_bom(text):
    cleaned = rcv.clean_llm_output(text)
    assert "\ufeff" not in cleaned
    assert rcv.parse_run_config(cleaned) == (VALID, [])


@pytest.mark.parametrize("prefix", ["\ufeff\ufeff", "\n\ufeff"], ids=["two", "after-newline"])
def test_bom_in_file_is_reported(prefix):
    errors = rcv.parse_run_config(prefix + VALID_TEXT)[1]
    assert len(errors) == 1 and "BOM" in errors[0]
    assert "RunMetadata is missing" not in errors[0]


def test_single_leading_bom_is_valid():
    assert rcv.parse_run_config("\ufeff" + VALID_TEXT) == (VALID, [])


@pytest.mark.parametrize("memory", ["256M", "256Mi", '"256M"', "'256Mi'"])
def test_clean_memory_unit(memory):
    text = VALID_TEXT.replace("Memory: 256", f"Memory: {memory}")
    assert rcv.parse_run_config(rcv.clean_llm_output(text)) == (VALID, [])


@pytest.mark.parametrize("memory", ["1G", "256MB", "0.5M", "0256M"])
def test_clean_memory_other_unit(memory):
    cleaned = rcv.clean_llm_output(VALID_TEXT.replace("Memory: 256", f"Memory: {memory}"))
    assert f"Memory: {memory}\n" in cleaned
    errors = rcv.parse_run_config(cleaned)[1]
    assert any("RunMetadata.Memory" in e for e in errors)


def test_clean_memory_unit_keeps_comment():
    cleaned = rcv.clean_llm_output(VALID_TEXT.replace("Memory: 256", "Memory: 256M  # MB"))
    assert "Memory: 256  # MB\n" in cleaned
    assert rcv.parse_run_config(cleaned) == (VALID, [])


@pytest.fixture
def files(tmp_path):
    good = tmp_path / "good.yaml"
    good.write_text(VALID_TEXT)
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(make(Memory=0)))
    return good, bad


def test_cli_mixed_files(files, capsys):
    good, bad = files
    assert rcv.main([str(good), str(bad)]) == 1
    out = capsys.readouterr().out
    assert str(bad) in out and "RunMetadata.Memory" in out
    assert str(good) not in out


def test_cli_all_valid(files, capsys):
    assert rcv.main([str(files[0])]) == 0
    assert capsys.readouterr().out == ""


def test_cli_no_args(capsys):
    assert rcv.main([]) == 1
    assert "Usage" in capsys.readouterr().out


def test_cli_unreadable_file(tmp_path, capsys):
    missing = tmp_path / "missing.yaml"
    assert rcv.main([str(missing)]) == 1
    assert str(missing) in capsys.readouterr().out
