import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from tester_config import TesterConfig as ConfigUnderTest


def test_multiple_vmms_have_independent_configs():
    tester = ConfigUnderTest.__new__(ConfigUnderTest)

    tester.config = {
        "source": {"base": "/tmp"},
        "tools": {
            "vmm": ["system"],
            "compiler": ["system"],
        },
    }

    tester.variants = [
        {
            "build": {
                "platform": "qemu",
                "arch": "x86_64",
                "build_tool": "make",
            },
            "runs": [
                {
                    "run_tool": "vmm",
                    "hypervisor": "none",
                }
            ],
        }
    ]

    tester.target_configs = []

    vmms = [
        {"platform": "qemu", "path": "/usr/bin/qemu-system-x86_64"},
        {"platform": "qemu", "path": "/usr/bin/qemu-system-x86_64-microvm"},
    ]

    compilers = [{"type": "gcc", "path": "/usr/bin/gcc"}]

    tester.generate_target_configs(
        plat="qemu",
        arch="x86_64",
        sys_arch="x86_64",
        sys_vmms=vmms,
        sys_compilers=compilers,
        build_tools=["make"],
        run_tools=["vmm"],
    )

    configs = tester.get_target_configs()

    assert len(configs) == 2

    assert configs[0]["run"]["vmm"]["path"] == "/usr/bin/qemu-system-x86_64"
    assert configs[1]["run"]["vmm"]["path"] == "/usr/bin/qemu-system-x86_64-microvm"

    assert configs[0] is not configs[1]
    assert configs[0]["build"] is not configs[1]["build"]

    configs[0]["build"]["platform"] = "modified"

    assert configs[1]["build"]["platform"] == "qemu"


def test_single_vmm():
    tester = ConfigUnderTest.__new__(ConfigUnderTest)

    tester.config = {
        "source": {"base": "/tmp"},
        "tools": {
            "vmm": ["system"],
            "compiler": ["system"],
        },
    }

    tester.variants = [
        {
            "build": {
                "platform": "qemu",
                "arch": "x86_64",
                "build_tool": "make",
            },
            "runs": [
                {
                    "run_tool": "vmm",
                    "hypervisor": "none",
                }
            ],
        }
    ]

    tester.target_configs = []

    tester.generate_target_configs(
        plat="qemu",
        arch="x86_64",
        sys_arch="x86_64",
        sys_vmms=[{"platform": "qemu", "path": "/usr/bin/qemu-system-x86_64"}],
        sys_compilers=[{"type": "gcc", "path": "/usr/bin/gcc"}],
        build_tools=["make"],
        run_tools=["vmm"],
    )

    configs = tester.get_target_configs()

    assert len(configs) == 1
    assert configs[0]["run"]["vmm"]["path"] == "/usr/bin/qemu-system-x86_64"


def test_no_vmm():
    tester = ConfigUnderTest.__new__(ConfigUnderTest)

    tester.config = {
        "source": {"base": "/tmp"},
        "tools": {
            "vmm": ["system"],
            "compiler": ["system"],
        },
    }

    tester.variants = [
        {
            "build": {
                "platform": "qemu",
                "arch": "x86_64",
                "build_tool": "make",
            },
            "runs": [
                {
                    "run_tool": "vmm",
                    "hypervisor": "none",
                }
            ],
        }
    ]

    tester.target_configs = []

    tester.generate_target_configs(
        plat="qemu",
        arch="x86_64",
        sys_arch="x86_64",
        sys_vmms=[],
        sys_compilers=[{"type": "gcc", "path": "/usr/bin/gcc"}],
        build_tools=["make"],
        run_tools=["vmm"],
    )

    configs = tester.get_target_configs()

    assert len(configs) == 1
    assert configs[0]["run"]["vmm"] is None
    assert configs[0]["run"]["runs"] == []


def test_run_filtering_for_different_architecture():
    tester = ConfigUnderTest.__new__(ConfigUnderTest)

    tester.config = {
        "source": {"base": "/tmp"},
        "tools": {
            "vmm": ["system"],
            "compiler": ["system"],
        },
    }

    tester.variants = [
        {
            "build": {
                "platform": "qemu",
                "arch": "x86_64",
                "build_tool": "make",
            },
            "runs": [
                {
                    "run_tool": "vmm",
                    "hypervisor": "kvm",
                }
            ],
        }
    ]

    tester.target_configs = []

    tester.generate_target_configs(
        plat="qemu",
        arch="x86_64",
        sys_arch="aarch64",
        sys_vmms=[{"platform": "qemu", "path": "/opt/qemu-A"}],
        sys_compilers=[{"type": "gcc", "path": "/usr/bin/gcc"}],
        build_tools=["make"],
        run_tools=["vmm"],
    )

    configs = tester.get_target_configs()

    assert len(configs) == 1
    assert configs[0]["run"]["runs"] == []


def test_multiple_vmms_with_real_constructor(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("source:\n  base: /tmp\n", encoding="utf-8")

    tester = ConfigUnderTest(
        variants_file=str(PROJECT_ROOT / "src/variants.yaml"),
        config_file=str(config_file),
    )

    vmms = [
        {"platform": "qemu", "path": "/opt/qemu-A"},
        {"platform": "qemu", "path": "/opt/qemu-B"},
    ]

    compilers = [
        {"type": "gcc", "path": "/usr/bin/gcc"},
        {"type": "clang", "path": "/usr/bin/clang"},
    ]

    tester.generate_target_configs(
        plat="qemu",
        arch="x86_64",
        sys_arch="x86_64",
        sys_vmms=vmms,
        sys_compilers=compilers,
        build_tools=["make"],
        run_tools=["vmm"],
    )

    configs = tester.get_target_configs()

    assert len(configs) > 0

    combinations = {(c["build"]["compiler"]["type"], c["run"]["vmm"]["path"]) for c in configs}

    assert combinations == {
        ("gcc", "/opt/qemu-A"),
        ("gcc", "/opt/qemu-B"),
        ("clang", "/opt/qemu-A"),
        ("clang", "/opt/qemu-B"),
    }

    assert len({id(c["run"]) for c in configs}) == len(configs)
