"""
Validation of RunConfig files and cleaning of raw LLM answers.

Command line: python run_config_validation.py FILE...
"""

# pylint: disable=unidiomatic-typecheck  # bool is an int: only an exact int is accepted

import re
import sys
from typing import Any, Optional

import yaml

TESTING_TYPES = ("no-command", "curl", "list-of-commands")
TOP_LEVEL_KEYS = (
    "RunMetadata",
    "TestingType",
    "ListOfCommands",
    "ExpectedOutput",
    "UnikernelBootupTime",
)
_FENCE_RE = re.compile(r"```[^\n`]*\n(.*?)(?:```|\Z)", re.DOTALL)
_KEY_LINE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*\s*:(\s|$)")
_MEMORY_UNIT_RE = re.compile(
    r"""^([ \t]*Memory[ \t]*:[ \t]*)(["']?)([1-9]\d*)Mi?\2(?=[ \t\r]*$|[ \t]+#)""", re.MULTILINE
)
# Well above the largest committed value, and it catches sizes written in KB.
MAX_MEMORY_MB = 32768


# safe_load silently keeps the last of two equal keys.
class _UniqueKeyLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    def compose_mapping_node(self, anchor):
        node = super().compose_mapping_node(anchor)
        seen = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                if (key.tag, key.value) in seen:
                    raise yaml.composer.ComposerError(
                        None,
                        None,
                        f"duplicate key {key.value!r} on line {key.start_mark.line + 1}",
                        key.start_mark,
                    )
                seen.add((key.tag, key.value))
        return node


def _check_int(value: Any, path: str, minimum: int, maximum: Optional[int] = None) -> Optional[str]:
    """
    Return an error message unless value is an integer (not a bool) in [minimum, maximum].
    """
    if type(value) is int and value >= minimum and (maximum is None or value <= maximum):
        return None
    if maximum is not None:
        return f"{path} must be an integer between {minimum} and {maximum}, got {value!r}"
    return f"{path} must be an integer {'> 0' if minimum == 1 else '>= 0'}, got {value!r}"


def _check_str_list(value: Any, path: str) -> Optional[str]:
    """
    Return an error message unless value is a non-empty list of non-empty strings.
    """
    if (
        isinstance(value, list)
        and value
        and all(isinstance(item, str) and item.strip() for item in value)
    ):
        return None
    return f"{path} must be a non-empty list of non-empty strings, got {value!r}"


def _check_expected_output(value: Any) -> Optional[str]:
    """
    Return an error message unless value is a non-empty list of non-empty strings or numbers.
    """
    path = "ExpectedOutput"
    if not isinstance(value, list) or not value:
        return f"{path} must be a non-empty list of strings or numbers, got {value!r}"
    for item in value:
        if type(item) is bool:
            return f"{path} item {str(item).lower()} is a boolean; quote the value"
        if isinstance(item, str):
            if not item.strip():
                return f"{path} must not contain empty strings, got {item!r}"
        elif type(item) not in (int, float):
            return f"{path} items must be strings or numbers, got {item!r}"
    return None


def _validate_run_metadata(meta: Any) -> list[str]:
    if not isinstance(meta, dict):
        return [f"RunMetadata must be a mapping, got {meta!r}"]

    errors: list[Optional[str]] = []
    memory = meta.get("Memory")
    errors.append(_check_int(memory, "RunMetadata.Memory", 1, MAX_MEMORY_MB))

    networking = meta.get("Networking")
    if "Networking" in meta and not isinstance(networking, bool):
        errors.append(f"RunMetadata.Networking must be a boolean, got {networking!r}")

    if "ExposedPort" not in meta or "PublicPort" not in meta:
        errors.append(
            "RunMetadata.ExposedPort and RunMetadata.PublicPort are required; "
            "use 0 when Networking is false"
        )
    for name in ("ExposedPort", "PublicPort"):
        if name in meta:
            errors.append(_check_int(meta[name], f"RunMetadata.{name}", 0, 65535))

    public = meta.get("PublicPort")
    if networking is True and type(public) is int and public < 1:
        errors.append(f"RunMetadata.PublicPort must be > 0 when Networking is true, got {public!r}")
    return [e for e in errors if e]


def validate_run_config(data: dict) -> list[str]:
    """
    Return the list of rule violations of a parsed RunConfig (empty when valid).
    """
    for key in data:
        if isinstance(key, str) and key.startswith("\ufeff"):
            return [
                f"top-level key {key!r} starts with a byte order mark (BOM); "
                "save the file as UTF-8 without BOM"
            ]

    errors: list[Optional[str]] = []
    if "RunMetadata" not in data:
        errors.append("RunMetadata is missing")
    else:
        errors.extend(_validate_run_metadata(data["RunMetadata"]))

    testing_type = data.get("TestingType")
    if not isinstance(testing_type, str) or testing_type not in TESTING_TYPES:
        errors.append(
            f"TestingType must be one of {', '.join(TESTING_TYPES)}, got {testing_type!r}"
        )
    elif testing_type != "no-command":
        errors.append(_check_str_list(data.get("ListOfCommands"), "ListOfCommands"))

    errors.append(_check_expected_output(data.get("ExpectedOutput")))

    if "UnikernelBootupTime" in data:
        errors.append(_check_int(data["UnikernelBootupTime"], "UnikernelBootupTime", 1))
    return [e for e in errors if e]


def parse_run_config(text: str) -> tuple[Optional[dict], list[str]]:
    """
    Parse RunConfig text (without cleaning it) and validate it.
    """
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as e:
        first_line = (str(e).strip().splitlines() or [""])[0]
        return None, [f"cannot parse YAML: {first_line}"]
    if not isinstance(data, dict):
        return None, [f"top level must be a mapping, got {type(data).__name__}"]
    return data, validate_run_config(data)


def _is_prose(line: str) -> bool:
    # Unindented ] } # are YAML too: end of a flow collection, comment.
    return bool(line.strip()) and not (
        line[0] in " \t]}#" or line.startswith("- ") or _KEY_LINE_RE.match(line)
    )


def clean_llm_output(text: str) -> str:
    """
    Remove think blocks, code fences and prose around the YAML of an LLM answer.
    """
    text = text.replace("\ufeff", "")
    # The run scripts add the unit to Memory themselves.
    text = _MEMORY_UNIT_RE.sub(r"\1\3", text)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"<think>.*\Z", "", text, flags=re.DOTALL)

    def has_key(block: str) -> bool:
        return any(
            line.startswith(key + ":") for line in block.splitlines() for key in TOP_LEVEL_KEYS
        )

    fence = _FENCE_RE.search(text)
    if fence and not has_key(text[: fence.start()]):
        blocks = [m.group(1) for m in _FENCE_RE.finditer(text)]
        return next((b for b in blocks if has_key(b)), blocks[0]).strip()

    lines = text.splitlines()
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if any(line.startswith(key + ":") for key in TOP_LEVEL_KEYS)
        ),
        None,
    )
    if start is not None:
        lines = lines[start:]
        while lines and (not lines[-1].strip() or _is_prose(lines[-1])):
            lines.pop()
        text = "\n".join(lines)
    return text.strip()


def main(argv: list) -> int:
    """
    Check each RunConfig file as it is on disk; return 1 if any is invalid or unreadable.
    """
    if not argv:
        print("Usage: python run_config_validation.py FILE...")
        return 1

    status = 0
    for path in argv:
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            print(f"{path}: cannot read file: {e}")
            status = 1
            continue
        for error in parse_run_config(text)[1]:
            print(f"{path}: {error}")
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
