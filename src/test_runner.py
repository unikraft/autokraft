"""
This module provides TestRunner class to manage the test execution.
"""

import csv
import os
import subprocess
import time
from subprocess import PIPE, Popen, run
import shlex  # Add this import for safely splitting shell commands

import yaml

from target_setup import TargetSetup
from utils.base import Loggable
from utils.process_utils import terminate_buildkitd
from utils.setup_session import SessionSetup
from constants import get_tests_folder


class TestRunner(Loggable):
    """
    This TestRunner class is designed to manage the test execution.
    """

    def __init__(self, target: TargetSetup, o_app_dir: str, session: SessionSetup) -> None:
        """
        Initialize the TestRunner with a specific target configrations.

        :param targets: Specific TargetSetup object for TestRunner.
        """
        super().__init__()
        self.target = target
        self.test_app_dir = os.path.join(
            os.getcwd(), "test-app-config", "catalog" + o_app_dir.split("/catalog")[-1]
        )

        if not os.path.exists(self.test_app_dir):
            raise FileNotFoundError(f"Test app directory does not exist: {self.test_app_dir}")

        """
        TODO: I/O operations makes it slow, so I will load 
        the build and run configurations only once. 
        """
        with open(os.path.join(self.test_app_dir, "BuildConfig.yaml"), "r") as f:
            self.test_build_config = yaml.safe_load(f)

        with open(os.path.join(self.test_app_dir, "RunConfig.yaml"), "r") as f:
            self.test_run_config = yaml.safe_load(f)

        self.session_dir = session.session_dir
        self.session_reports_dir = session.session_reports_dir
        self.failed_runs = 0
        self.build_failed = False

        return None

    def _terminate_buildkitd(self) -> None:
        """
        Terminate the buildkitd process if it is running.
        """

        terminate_buildkitd()

    def _build_target(self) -> int:
        """
        Build the target setup.

        This method will execute the build configuration for the target.
        """

        build_script_path = os.path.join(self.target.build_config.dir, "build")

        if not os.path.exists(build_script_path):
            raise FileNotFoundError(f"Build script directory does not exist: {build_script_path}")

        self.logger.info(f"Building target: {self.target.id}")

        # Initialize log files with headers
        self._write_log_file(
            self.target.build_config.dir,
            "build_stdout.log",
            f"=== BUILD STARTED for {self.target.id} ===\n",
            mode="w",
        )
        self._write_log_file(
            self.target.build_config.dir,
            "build_stderr.log",
            f"=== BUILD STARTED for {self.target.id} ===\n",
            mode="w",
        )

        threshold_timeout = self.test_build_config.get("th_time", 300)

        # Terminate buildkitd process before starting kraft-based build
        if self.target.config['build']['build_tool'] == 'kraft':
            self._terminate_buildkitd()

        try:
            # Use subprocess.run with timeout for better control
            result = subprocess.run(
                ["bash", build_script_path],
                cwd=self.target.build_config.dir,
                capture_output=True,
                text=True,
                timeout=threshold_timeout,
                check=False,  # Don't raise exception on non-zero exit codes
            )

            self._write_log_file(
                self.target.build_config.dir, "build_stdout.log", result.stdout, mode="a+"
            )
            self._write_log_file(
                self.target.build_config.dir, "build_stderr.log", result.stderr, mode="a+"
            )
            self._write_log_file(
                self.target.build_config.dir,
                "build_returncode.log",
                str(result.returncode),
                mode="w",
            )

            if result.returncode != 0:
                self.logger.info(
                    f"[!] Build completed with non-zero exit code: {result.returncode}"
                )
                self._write_log_file(
                    self.target.build_config.dir,
                    "build_stdout.log",
                    f"\n=== BUILD FAILED with exit code {result.returncode} ===\n",
                    mode="a+",
                )
            else:
                self.logger.info(f"[✓] Build completed successfully")
                self._write_log_file(
                    self.target.build_config.dir,
                    "build_stdout.log",
                    f"\n=== BUILD COMPLETED SUCCESSFULLY ===\n",
                    mode="a+",
                )

        except subprocess.TimeoutExpired:
            self.logger.info(f"[✗] Build timed out after {threshold_timeout} seconds")
            # Append timeout information to existing logs
            timeout_msg = (
                f"\n=== BUILD TIMEOUT - Process killed after {threshold_timeout} seconds ===\n"
            )
            self._write_log_file(
                self.target.build_config.dir, "build_stderr.log", timeout_msg, mode="a+"
            )
            self._write_log_file(
                self.target.build_config.dir, "build_returncode.log", "-1", mode="w"
            )
        except Exception as e:
            self.logger.info(f"[✗] Build failed with exception: {e}")
            # Append error information to existing logs
            error_msg = f"\n=== BUILD ERROR: {str(e)} ===\n"
            self._write_log_file(
                self.target.build_config.dir, "build_stderr.log", error_msg, mode="a+"
            )
            self._write_log_file(
                self.target.build_config.dir, "build_returncode.log", "-2", mode="w"
            )

        return result.returncode if "result" in locals() else -1

    def _run_target(self, run_target_dir: str) -> Popen[bytes]:
        """
        Run the target setup.

        This method will execute the run configurations for the target.

        Args:
            run_target_dir (str): The directory where the target is running.

        Returns:
            bool: True if the process run was successful, False otherwise.
        """
        run_script_path = os.path.join(run_target_dir, "run")

        tests_index = run_target_dir.find(get_tests_folder())
        if tests_index == -1:
            self.logger.error(f"Directory does not contain '{get_tests_folder()}' segment, cannot write log file.")
            raise ValueError(f"Directory does not contain '{get_tests_folder()}' segment")
        test_dir_structure = run_target_dir[tests_index + 1 :]

        # Creating a new path for the sessions
        # cwd + catalog_structure + session_name + test_dir_structure
        self.run_log_dir = os.path.join(self.session_dir, test_dir_structure)
        os.makedirs(self.run_log_dir, exist_ok=True)
        self.run_log_path = os.path.join(self.run_log_dir, "run.log")

        # Start run script in background
        with open(self.run_log_path, "w") as run_log_file:
            process = subprocess.Popen(
                ["bash", run_script_path],
                cwd=run_target_dir,
                stdout=run_log_file,
                stderr=run_log_file,
            )

        return process

    def _test_target_build(self, kernel_path: str) -> bool:
        """
        Returns True is the kernel is built successfully. By checking the kernel path.

        Args:
            kernel_path (str): The path to the kernel file.

        Returns:
            bool: True if the kernel is built successfully, False otherwise.
        """

        return True if os.path.exists(kernel_path) else False

    def _update_test_command(self, test_command: str, network_type: str) -> str:
        """
        Update the test command based on the network type.

        Args:
            test_command (str): The original test command.
            network_type (str): The type of network configuration.

        Returns:
            str: The updated test command.
        """
        if network_type == "bridge" or network_type == "tap":
            test_command = test_command.replace("https://", "")
            test_command = test_command.replace("http://", "")
            test_command = test_command.replace("localhost", "172.44.0.2")
            exposed_port = self.test_run_config.get("ExposedPort", 80)
            public_port = self.test_run_config.get("PublicPort", 8080)
            test_command = test_command.replace(str(public_port), str(exposed_port))
        
        return test_command

    def _test_curl_run(self, run_config) -> tuple[int, str]:
        """
        Test the curl run for the target setup.

        This method will execute the curl command to test the target's run configuration.
        """
        self.logger.info(f"Testing curl run for target: {self.target.id}")

        test_command = self.test_run_config.get("ListOfCommands", ["curl http://localhost:8080"])[0]
        network_type = run_config.config.get("networking", "none")
       
        test_command = self._update_test_command(test_command, network_type)

        self.logger.info(f"Executing test command: {test_command}")

        try:
            result = subprocess.run(
                list(test_command.split()),
                capture_output=True,
                text=True,
                timeout=4,  # Timeout for the curl command
            )
            run_log = result.stdout + result.stderr
            output = result.stdout.replace("\r", "").replace("\t", "").strip()
            # self.logger.info(f"Curl command output: {output}")
            # self.logger.info(f"Curl command error: {result.stderr}")

            if result.returncode == 0:
                self.logger.info("[✓] Curl test passed")
                run_log += "\n[✓] Curl command  executed\n"
            else:
                self.logger.info("[✗] Curl test failed")
                run_log += "\n[✗] Curl command failed\n"

            return_code = result.returncode
        except Exception as e:
            self.logger.info(f"[✗] Curl test encountered an error: {e}")
            run_log = f"[✗] Curl command failed with error: {e}\n"
            return_code = -1

        return return_code, run_log

    def _test_list_of_commands_run(self, run_config) -> tuple[int, str]:
        """
        Test the list of commands run for the target setup.

        This method will execute the list of commands to test the target's run configuration.
        """
        self.logger.info(f"Testing list of commands run for target: {self.target.id}")

        return_code, run_log = 0, ""

        try:
            for command in self.test_run_config.get("ListOfCommands", []):
                network_type = run_config.config.get("networking", "none")
                command = self._update_test_command(command, network_type)
                self.logger.info(f"Executing command: {command}")
                result = subprocess.run(
                    list(command.split()),
                    capture_output=True,
                    text=True,
                    timeout=4,
                )
                run_log = result.stdout + result.stderr
                output = result.stdout.replace("\r", "").replace("\t", "").strip()

                if result.returncode != 0:
                    self.logger.warning(
                        f"[✗] Command '{command}' failed with error: {result.stderr}"
                    )
                    run_log += f"\n[✗] Command '{command}' failed\n"
                    return_code = result.returncode
                    break
        except Exception as e:
            self.logger.error(f"[✗] Error executing list of commands: {e}")
            run_log += f"[✗] Error executing list of commands: {e}\n"
            return_code = -1

        return return_code, run_log

    def _test_no_commands_run(self, process_exit_code: int | None = None) -> tuple[int, str]:
        """
        Test the no commands run for the target setup.
        """
        self.logger.info(f"Testing no commands run for target: {self.target.id}")

        with open(self.run_log_path, "r") as run_log_file:
            run_log = run_log_file.read()

        if process_exit_code is not None and process_exit_code != 0:
            self.logger.error(
                f"[✗] Target {self.target.id} exited early with code {process_exit_code}"
            )
            return process_exit_code, run_log

        return 0, run_log

    def _validate_run(self, run_log: str) -> bool:
        """
        Validate the run log and return code.

        This method will check the run log for specific keywords to determine if the run was successful.
        """
        possible_outputs = self.test_run_config.get(
            "ListOfCommands", ["Hwllo, World!", "Bye world"]
        )
        string_found = False

        for output in possible_outputs:
            for word in output.split():
                if word.lower() in run_log.lower():
                    string_found = True
                    self.logger.info(f"[✓] Found expected output: {output}")
                    break

            if output.lower() in run_log.lower():
                string_found = True
                self.logger.info(f"[✓] Found expected output: {output}")
                break

        return string_found

    def _write_row_to_csv(self, row_dict: dict, csv_path: str) -> None:
        """
        Appends a row to a CSV file. Writes headers if the file does not exist.

        :param row_dict: Dictionary where keys are column names and values are row values
        :param csv_path: Path to the CSV file
        """
        file_exists = os.path.isfile(csv_path)

        with open(csv_path, mode="a", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=row_dict.keys())

            if not file_exists:
                writer.writeheader()  # Write headers only once

            writer.writerow(row_dict)

    def _update_build_report(self, target: TargetSetup, return_code: int, success: bool) -> None:
        """
        Update the build report with the target's build status.

        Args:
            target (TargetSetup): The target setup object.
            return_code (int): The return code from the build process.
            success (bool): Whether the build was successful or not.
        """
        build_config = target.config["build"]
        compiler_info = build_config.pop("compiler", {})
        flat_dict = {
            "build_no": target.id,
            "status": "pass" if return_code == 0 and success else "fail",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "compiler_type": compiler_info.get("type", ""),
            **build_config,
        }

        report_path = os.path.join(self.session_reports_dir, "build_report.csv")
        self._write_row_to_csv(flat_dict, report_path)
        self.logger.info(f"[✓] Build report updated for target {target.id}")

    def _update_run_report(
        self, run_config, build_no: int, run_return_code: int, output_matched: bool
    ) -> None:
        """
        Update the run report with the target's run status.

        Args:
            run_config (RunConfig): The run configuration object.
            run_return_code (int): The return code from the run process.
            output_matched (bool): Whether the output matched the expected output or not.
        """
        status = "fail"

        if run_return_code == 0 and output_matched:
            status = "pass"

        flat_dict = {
            "build_no": build_no,
            "run_id": run_config.dir.split("/")[-1],
            "status": status,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "return_code": run_return_code,
            "output_matched": output_matched,
            **run_config.config,
        }

        report_path = os.path.join(self.session_reports_dir, "run_report.csv")
        self._write_row_to_csv(flat_dict, report_path)
        self.logger.info(
            f"[✓] Run report updated for target {run_config.dir.split('/')[-1]} with status {status}"
        )

    def _write_log_file(self, directory: str, filename: str, data: str, mode: str = "w") -> str:
        """
        Writes the given data to a file in the specified directory.
        Creates the directory if it does not exist.

        Args:
            directory (str): The directory path where the log file will be saved.
            filename (str): The name of the log file (e.g., 'build.log').
            data (str): The content to write into the log file.
            mode (str): File mode - 'w' for overwrite, 'a+' for append (default: 'w').

        Returns:
            str: The path to the log file if written successfully, otherwise an error message.
        """
        # TODO: Update this to the test app directory variable
        tests_index = directory.find(get_tests_folder())
        if tests_index == -1:
            self.logger.error(f"Directory does not contain '{get_tests_folder()}' segment, cannot write log file.")
            raise ValueError(f"Directory does not contain '{get_tests_folder()}' segment")
        test_dir_structure = directory[tests_index + 1 :]

        # Creating a new path for the sessions
        # cwd + catalog_structure + session_name + test_dir_structure
        directory = os.path.join(self.session_dir, test_dir_structure)

        try:
            os.makedirs(directory, exist_ok=True)  # Ensure the directory exists
            file_path = os.path.join(directory, filename)
            with open(file_path, mode, encoding="utf-8") as f:
                f.write(data)
            self.logger.info(
                f"[✓] Log {'appended to' if 'a' in mode else 'written to'} {file_path}"
            )
            return file_path
        except Exception as e:
            error_message = f"Failed to write log to {filename} in {directory}: {e}"
            self.logger.error(f"[✗] {error_message}")
            raise Exception(error_message)

    def run_test(self) -> None:
        """
        Run the test for the target setup.

        This method will execute the build and run configurations for the target.
        """
        self.logger.info(f"Running tests for target: {self.target.id}")
        self.failed_runs = 0
        self.build_failed = False

        build_return_code, build_success = 0, True
        if self.target.build_config.is_example and self.target.config['build']['build_tool'] == 'make':
            pass
        else:
            # Build the target before running tests(upto 2 mins)
            build_return_code = self._build_target()
            # Test if the build was successful
            print("----------------------",self.target.build_config.kernel_path)
            build_success = self._test_target_build(self.target.build_config.kernel_path)
            # Update the build status in the test-app-config/build_report.csv
            self._update_build_report(self.target, build_return_code, build_success)
        # WARNING: TODO: Update the condition after keeping runtime_kernel created by kraft fetched by oci registry 
        if build_return_code == 0 and build_success or (self.target.build_config.is_example and self.target.config['build']['build_tool'] == 'kraft'):
            self.logger.info(f"[✓] Build successful for target: {self.target.id}")

            # Iterate over each of the runs
            for idx, run_config in enumerate(self.target.run_configs):

                self.logger.info(f"Running configuration: {run_config.dir}")
                # self.logger.info(f"\tRun configuration of {idx + 1} is {run_config.config}")
                running_process = self._run_target(run_config.dir)
                self.logger.info(
                    f"[✓] Target {self.target.id} is running with PID: {running_process.pid}"
                )

                self.logger.info(
                    f"Waiting for the unikernel to start...{self.test_run_config.get('UnikernelBootupTime', 10)} seconds"
                )
                time.sleep(self.test_run_config.get("UnikernelBootupTime", 10))

                if (
                    self.test_run_config["TestingType"] == "curl"
                    or self.test_run_config["TestingType"] == "list-of-commands"
                ):
                    if self.test_run_config["TestingType"] == "curl":
                        # Complete the curl test
                        run_return_code, run_log = self._test_curl_run(run_config)
                    else:
                        # complete the list of commands test
                        run_return_code, run_log = self._test_list_of_commands_run(run_config)
                    # Kill the running process
                    running_process.terminate()
                    self.logger.info(
                        f"[✓] Target {self.target.id} with PID: {running_process.pid} has been terminated"
                    )
                else:
                    # Check whether the guest exited on its own before terminating it
                    early_exit_code = running_process.poll()
                    if early_exit_code is None:
                        running_process.terminate()
                        self.logger.info(
                            f"[✓] Target {self.target.id} with PID: {running_process.pid} has been terminated"
                        )
                    # Test for no commands
                    run_return_code, run_log = self._test_no_commands_run(early_exit_code)

                # Now I need to validate the test
                output_matched = self._validate_run(run_log)
                if run_return_code != 0 or not output_matched:
                    self.failed_runs += 1

                # Update the run log file
                self._write_log_file(run_config.dir, "complete_run.log", run_log, mode="w")

                # Update the run report
                self._update_run_report(run_config, self.target.id, run_return_code, output_matched)

                # Terminate buildkitd process after each kraft-based run
                if self.target.config['build']['build_tool'] == 'kraft':
                    self._terminate_buildkitd()
                    self.logger.info(f"[✓] Terminated buildkitd process after kraft-based run {idx + 1} for target: {self.target.id}")

        else:
            self.build_failed = True
            self.logger.info(f"[✗] Build failed for target: {self.target.id}")

        return
