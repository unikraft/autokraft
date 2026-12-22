"""
Unit tests for src/utils/logger.py.

Run from the repository root with:
    python -m unittest discover -s tests -v
"""

import io
import logging
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

# Test method names describe the scenario, so they do not need docstrings.
# pylint: disable=wrong-import-position,missing-function-docstring
from utils.logger import setup_logger  # noqa: E402


class SetupLoggerTest(unittest.TestCase):
    """Check that each message is written once, even if the root logger has a handler."""

    LOGGER_NAME = "test_framework_logger_test"

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.log_file = os.path.join(self.tmp_dir.name, "run.log")

        self.console = io.StringIO()
        self.root_handler = logging.StreamHandler(self.console)
        logging.getLogger().addHandler(self.root_handler)
        self.addCleanup(logging.getLogger().removeHandler, self.root_handler)
        self.addCleanup(self._close_logger)

    def _close_logger(self):
        logger = logging.getLogger(self.LOGGER_NAME)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()

    def test_message_is_written_once(self):
        with mock.patch("sys.stderr", self.console):
            logger = setup_logger(self.LOGGER_NAME, log_file=self.log_file)

        logger.info("Main Started")

        self.assertEqual(self.console.getvalue().count("Main Started"), 1)
        with open(self.log_file, encoding="utf-8") as stream:
            self.assertEqual(stream.read().count("Main Started"), 1)


if __name__ == "__main__":
    unittest.main()
