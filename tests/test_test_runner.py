"""
Unit tests for failure reporting in src/test_runner.py.

Run from the repository root with:
    python3 -m unittest discover -s tests -v

Subprocesses, sleeps, and report writing are mocked or confined to a temporary
directory so nothing is built or booted.
"""

import csv
import logging
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

# Test method names describe the scenario, so they do not need docstrings.
# pylint: disable=wrong-import-position,missing-function-docstring,protected-access
from test_runner import TestRunner  # noqa: E402


def make_runner(tmpdir, testing_type="no-command", is_example=True, build_tool="make"):
    """Build a minimal TestRunner without touching real test-app-config files."""
    runner = object.__new__(TestRunner)
    runner.logger = logging.getLogger("test_framework.test_runner_unit")
    runner.failed_runs = 0
    runner.build_failed = False
    runner.session_dir = tmpdir
    runner.session_reports_dir = tmpdir
    runner.run_log_path = os.path.join(tmpdir, "run.log")
    with open(runner.run_log_path, "w", encoding="utf-8") as stream:
        stream.write("qemu: failed to start\n")

    run_config = SimpleNamespace(
        dir=os.path.join(tmpdir, "tests", "run-01"),
        config={"network": "none", "vmm": "qemu"},
    )
    runner.target = SimpleNamespace(
        id=1,
        config={"build": {"build_tool": build_tool}},
        build_config=SimpleNamespace(
            is_example=is_example,
            kernel_path=os.path.join(tmpdir, "kernel"),
        ),
        run_configs=[run_config],
    )
    runner.test_run_config = {
        "TestingType": testing_type,
        "UnikernelBootupTime": 0,
    }
    return runner


class TestNoCommandsRun(unittest.TestCase):
    """_test_no_commands_run() propagates non-zero early exit codes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.runner = make_runner(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_still_running_returns_zero(self):
        code, log = self.runner._test_no_commands_run(None)
        self.assertEqual(code, 0)
        self.assertIn("failed to start", log)

    def test_zero_exit_returns_zero(self):
        code, _ = self.runner._test_no_commands_run(0)
        self.assertEqual(code, 0)

    def test_nonzero_exit_propagated(self):
        code, _ = self.runner._test_no_commands_run(1)
        self.assertEqual(code, 1)

    def test_signal_exit_propagated(self):
        code, _ = self.runner._test_no_commands_run(-15)
        self.assertEqual(code, -15)


class TestRunTestFailureTracking(unittest.TestCase):
    """run_test() tracks failed runs and failed builds accurately."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with

    def tearDown(self):
        self.tmp.cleanup()

    def read_report(self):
        report_path = os.path.join(self.tmp.name, "run_report.csv")
        with open(report_path, "r", encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    @mock.patch("test_runner.time.sleep")
    def test_no_command_early_nonzero_exit_marks_failure(self, _sleep):
        runner = make_runner(self.tmp.name)
        proc = SimpleNamespace(pid=1234, poll=mock.Mock(return_value=1), terminate=mock.Mock())
        with (
            mock.patch.object(runner, "_run_target", return_value=proc),
            mock.patch.object(runner, "_validate_run", return_value=False),
            mock.patch.object(runner, "_write_log_file"),
        ):
            runner.run_test()

        proc.terminate.assert_not_called()
        self.assertEqual(runner.failed_runs, 1)
        self.assertFalse(runner.build_failed)
        rows = self.read_report()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "fail")
        self.assertEqual(rows[0]["return_code"], "1")

    @mock.patch("test_runner.time.sleep")
    def test_no_command_still_running_terminates_and_passes(self, _sleep):
        runner = make_runner(self.tmp.name)
        proc = SimpleNamespace(pid=1234, poll=mock.Mock(return_value=None), terminate=mock.Mock())
        with (
            mock.patch.object(runner, "_run_target", return_value=proc),
            mock.patch.object(runner, "_validate_run", return_value=True),
            mock.patch.object(runner, "_write_log_file"),
        ):
            runner.run_test()

        proc.terminate.assert_called_once_with()
        self.assertEqual(runner.failed_runs, 0)
        self.assertFalse(runner.build_failed)
        rows = self.read_report()
        self.assertEqual(rows[0]["status"], "pass")
        self.assertEqual(rows[0]["return_code"], "0")

    @mock.patch("test_runner.time.sleep")
    def test_no_command_early_zero_exit_skips_terminate(self, _sleep):
        runner = make_runner(self.tmp.name)
        proc = SimpleNamespace(pid=1234, poll=mock.Mock(return_value=0), terminate=mock.Mock())
        with (
            mock.patch.object(runner, "_run_target", return_value=proc),
            mock.patch.object(runner, "_validate_run", return_value=True),
            mock.patch.object(runner, "_write_log_file"),
        ):
            runner.run_test()

        proc.terminate.assert_not_called()
        self.assertEqual(runner.failed_runs, 0)

    @mock.patch("test_runner.time.sleep")
    def test_output_mismatch_marks_failure(self, _sleep):
        runner = make_runner(self.tmp.name)
        proc = SimpleNamespace(pid=1234, poll=mock.Mock(return_value=None), terminate=mock.Mock())
        with (
            mock.patch.object(runner, "_run_target", return_value=proc),
            mock.patch.object(runner, "_validate_run", return_value=False),
            mock.patch.object(runner, "_write_log_file"),
        ):
            runner.run_test()

        self.assertEqual(runner.failed_runs, 1)
        rows = self.read_report()
        self.assertEqual(rows[0]["status"], "fail")

    def test_build_failure_sets_build_failed(self):
        runner = make_runner(self.tmp.name, is_example=False, build_tool="make")
        with (
            mock.patch.object(runner, "_build_target", return_value=2),
            mock.patch.object(runner, "_test_target_build", return_value=False),
            mock.patch.object(runner, "_update_build_report"),
            mock.patch.object(runner, "_run_target") as run_target,
        ):
            runner.run_test()

        run_target.assert_not_called()
        self.assertTrue(runner.build_failed)
        self.assertEqual(runner.failed_runs, 0)


if __name__ == "__main__":
    unittest.main()
