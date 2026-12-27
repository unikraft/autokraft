# autokraft

## Automate Unikraft testing

![License](https://img.shields.io/badge/license-BSD--3--Clause-blue.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![GSoC](https://img.shields.io/badge/GSoC-2025-orange)
![Code Style: Black](https://img.shields.io/badge/code%20style-black-000000.svg)

A modular and extensible Python-based testing framework for validating Unikraft unikernel builds across various configurations, platforms, and environments.
This tool is designed to be seamlessly integrated into the CI/CD pipelines of the Unikraft ecosystem.

## Overview

This project aims to:

- Automate configuration, building, and testing of Unikraft unikernels.
- Support a wide range of configuration options: VMMs, hypervisors, architectures, and boot protocols.
- Integrate tightly with the [`catalog`](https://github.com/unikraft/catalog) and [`catalog-core`](https://github.com/unikraft/catalog-core) repositories.
- Run as part of Unikraft's CI/CD workflows to validate pull requests automatically.

## Requirements

For running the framework, you need packages required to build and run Unikraft applications, and the frameworks own dependencies.
Follow the steps:

1. Install base packages, QEMU, Docker Firecracker, Clang as instructed in the [`Requirements` section in the `catalog-core` repository](https://github.com/unikraft/catalog-core#requirements).
   Be sure to follow the [instructions to configure QEMU bridged networking](https://github.com/unikraft/catalog-core#qemu):

   ```console
   test -d /etc/qemu || sudo mkdir /etc/qemu
   echo "allow all" | sudo tee /etc/qemu/bridge.conf
   ```

1. Install [KraftKit](https://github.com/unikraft/kraftkit):

   ```console
   curl --proto '=https' --tlsv1.2 -sSf https://get.kraftkit.sh | sh
   ```

1. Install Python3 and Python3 package management tools: `python3`, `python3-pip`, `python3-venv`.
   On Ubuntu/Debian or other `apt`-based distributions, use the following command:

   ```console
   sudo apt install python3 python-is-python3 python3-pip python3-venv
   ```

## Set Up and Run the Testing Framework

### Initial Setup

Follow the steps below to set up the testing framework:

1. Clone the repository:

   ```console
   git clone https://github.com/unikraft/autokraft.git
   cd autokraft
   ```

1. Create a Python virtual environment:

   ```console
   python -m venv .venv
   source .venv/bin/activate
   ```

1. Install Python dependencies:

   ```console
   pip install -r requirements.txt
   ```

1. Configure the framework:

   Create the configuration file `src/config.yaml`, as a copy of the the `src/config.yaml.template` file:

   ```console
   cp src/config.yaml.template src/config.yaml
   ```

   Edit the `src/config.yaml` file and update the `base` path to point to the absolute path of your local Unikraft working directory.
   A sample configuration would be:

   ```yaml
   source:
     base: /home/monkey/razvand/orgs/unikraft/maintainer-tools/workdir
   ```

   > **Note:**
   > If local Unikraft repository isn't already set up then you need to clone and setup this [repo](https://github.com/unikraft-upb/maintainer-tools/tree/staging/workdir).

### Sudo Setup

This project uses a shell script that requires `sudo` access.
To avoid being prompted for a password every time the script runs, follow these steps:

- Open the sudoers file using the safe editor:

  ```console
  sudo visudo
  ```

- Add the following line at the end (replace `your_username` and `/path/to/dir`):

  ```text
  your_username ALL=(ALL) NOPASSWD: /path/to/dir
  ```

  ```text
  machine02 ALL=(ALL) NOPASSWD: /usr/bin/pkill, /usr/bin/kraft, /usr/sbin/ip, /usr/bin/rm, /usr/local/bin/firecracker-x86_64, /usr/bin/qemu-system-x86_64, /usr/bin/qemu-system-arm, /usr/bin/qemu-system-aarch64

  Defaults env_keep += "KRAFTKIT_NO_WARN_SUDO KRAFTKIT_BUILDKIT_HOST"
  ```

### Local Docker Registry Setup

The local Docker registry is **required** for testing catalog examples.
Set up a simple Docker registry with the following steps:

1. Create persistent storage directory:

   ```console
   mkdir -p ~/local-registry/data
   ```

1. Run the official registry container:

   ```console
   docker run -d --name local-registry \
     -p 5000:5000 \
     -v ~/local-registry/data:/var/lib/registry \
     registry:2
   ```

1. Verify the registry is running:

   ```console
   docker ps --filter name=local-registry
   ```

1. Test the registry API:

   ```console
   curl http://localhost:5000/v2/_catalog
   # Should return: {"repositories":[]}
   ```

The registry will be accessible at `http://localhost:5000`.
It is used by the framework when testing catalog examples that require container image operations.

### Running the Framework

To run the framework, use the following command:

```console
python src/main.py /absolute/path/to/app/dir
```

Make sure the path you provide is absolute (i.e., it starts with `/`).
This should point to the specific application directory inside your catalog repository.


### Command Line Arguments

The framework supports the following optional arguments:

- `-n, --test-session-name`:
  Specify a custom test session name.
  If not provided, a 'session' will be used as default name.

  ```console
  python src/main.py /absolute/path/to/app/dir -n my_test_session
  ```

- `-t, --target-no`:
  Run tests for specific targets only. Supports multiple formats:
  - Comma-separated: `1,3,5` - Run targets 1, 3, and 5
  - Range with colon: `1:5` - Run targets 1 through 5
  - Range with dash: `1-5` - Run targets 1 through 5
  - Mixed formats: `1,3:5,7` - Run target 1, targets 3-5, and target 7
  - Space-separated: `1 3 5` - Run targets 1, 3, and 5

  ```console
  # Run specific targets
  python src/main.py /absolute/path/to/app/dir -t 1,3,5

  # Run a range of targets
  python src/main.py /absolute/path/to/app/dir -t 1:5

  # Combined example with custom session name
  python src/main.py /absolute/path/to/app/dir -n my_session -t 2:4,7
  ```

- `-v, --verbose`:
  Enable verbose output with debug-level logging.

  ```console
  python src/main.py /absolute/path/to/app/dir -v
  ```

  > **Note:**
  > Target numbers use 1-based indexing (first target is 1, not 0).
  > If no target numbers are specified, all available targets will be tested.

- `-r, --rebuild-runtime`:
  Rebuild the runtime kernels of the selected targets even if they already exist in `runtime_kernels/`.
  Use it after changing Unikraft or the runtime application.
  It only affects example applications (see [Runtime Kernels](#runtime-kernels)).

  ```console
  python src/main.py /absolute/path/to/catalog/examples/httpserver-nodejs18 -r
  ```

### Runtime Kernels

Example applications such as `catalog/examples/httpserver-nodejs18` don't build their own kernel.
They run on a runtime from `catalog/library`, chosen by the `runtime:` entry in their `Kraftfile`; `node:18`, for example, maps to `catalog/library/node/18`.

Before testing an example, the framework checks that each selected target has its runtime kernel in `runtime_kernels/<runtime>/`:

1. If all the kernels exist, the framework reuses them and generates nothing.
1. If some are missing, it generates the runtime configurations in `.runtime_tests/` and `.runtime_app/` and builds only the missing kernels.
   It removes both temporary directories at the end, including after an error or `Ctrl+C`.

To force a rebuild, pass `--rebuild-runtime` or delete the kernel files from `runtime_kernels/<runtime>/`.

### Running the Unit Tests

The unit tests need no network access and no API key.
Run them from the repository root, after installing the requirements:

```console
pip install -r requirements.txt
python -m pytest -q
```

`pytest` also runs the tests written with `unittest`.
The tests were run with Python 3.12 and 3.13.
On Python 3.14 the pinned requirements do not install.

## LLM Configuration

autokraft generates a missing `RunConfig.yaml` from the README of the application with an LLM.
The generated file is saved under `test-app-config/`, in the same place as the existing ones.

### API Key and Settings

Copy the example file and add your key:

```console
cp .env.example .env
```

`.env` is ignored by git.
The file defines three variables:

- `GROQ_API_KEY`:
  API key of the Groq provider.
  Generation stops with an error if it is missing.
- `AUTOKRAFT_LLM_PROVIDER`:
  LLM provider.
  Default: `groq`.
  Only `groq` is installed by `requirements.txt` (`langchain-groq`).
  Another provider needs its LangChain package (for example `langchain-openai`) and its API key.
  Set `AUTOKRAFT_LLM_MODEL` to a model of that provider too.
  Otherwise the Groq default model name is sent to it.
- `AUTOKRAFT_LLM_MODEL`:
  Model name.
  Default: `openai/gpt-oss-120b`.

A value is taken from the first of these that is set:

1. an argument passed explicitly in code;
2. a variable exported in the shell;
3. `.env`;
4. the default.

An empty or blank value counts as not set.

### When Generation Fails

If the LLM is not available, the API call fails or the answer is not a valid `RunConfig.yaml`, `python src/main.py` exits with status 1 and does not write any file.
When the answer is invalid, autokraft asks once more and adds the validation errors to the prompt.
autokraft does not retry an error returned by the API.
The Groq client retries some errors itself (for example HTTP 429 and 500) before it reports them.
An `M` or `Mi` suffix in the `Memory` value of the answer is removed before the file is saved.
A hand-written file must contain the plain number.

An existing `RunConfig.yaml` that is a YAML mapping is not generated or written again, so no LLM call or key is needed for it.

### Checking a RunConfig

To check files without calling the LLM:

```console
python src/utils/run_config_validation.py test-app-config/catalog/library/helloworld/RunConfig.yaml
```

The command prints the problems of each file and exits with status 1 if any file is invalid.
Both `ExposedPort` and `PublicPort` are required; use `0` when `Networking` is `false`.
`Memory` is a whole number of MB from 1 to 32768.
Duplicate keys, empty commands and a byte order mark before a top-level key are reported.

### Generating RunConfig Files Locally

RunConfig files are generated locally and committed.
CI does not generate them.
Without a committed file and without a key, the run stops with an error that says to generate the file locally with `-g` and commit it.
The message starts with `No RunConfig.yaml for <app> in test-app-config/; generate it locally with -g and commit it.`

Run these steps from the repository root, with the virtual environment from "Initial Setup" active (`source .venv/bin/activate`).

1. Generate the file without running any test:

   ```console
   python src/main.py /absolute/path/to/app/dir -g
   ```

2. Check the new `RunConfig.yaml` in `test-app-config/` with the validator from "Checking a RunConfig".
3. Commit only the new files in `test-app-config/`. Leave out `Makefile.uk` and the other files the run creates in the repository root.

## 🤝 Contributing

We welcome contributions from the community!
If you're interested in contributing to this testing framework, please read our [CONTRIBUTING.md](./CONTRIBUTING.md) guide for instructions on how to get started.

Whether it's reporting bugs, suggesting features, or submitting pull requests - your input is appreciated!

## 📄 License

This project is licensed under the [BSD 3-Clause License](./COPYING.md).

By contributing to this repository, you agree that your contributions will be licensed under the same terms.

