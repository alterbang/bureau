# Contributing to Bureau

Thank you for your interest in contributing to Bureau! You do not need to read
any Italian documentation to set up a development environment, locate
components, run tests, and submit a pull request.

For codebase conventions and invariants, read [AGENTS.md](AGENTS.md).

## 1. Set up a test environment

Bureau requires Python 3.11+ and (for frontend tests) Node.js. Always run Python
commands through the project virtualenv (`.venv`) after creating it. Use a
separate clone, not the one running your service. You do not need to run
the service installer to contribute.

If you plan to submit a pull request, fork the repository first and use
your fork's URL in the clone command below.

### Linux and macOS

On macOS, create the virtualenv with Python 3.11+ from Homebrew or python.org:
the `python3` in Apple's Command Line Tools is older.

```bash
git clone https://github.com/alterbang/bureau.git
cd bureau
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements/test.txt -c constraints.txt
```

### Windows (PowerShell)

```powershell
git clone https://github.com/alterbang/bureau.git
cd bureau
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements/test.txt -c constraints.txt
```

> **Note:** `requirements/test.txt` includes the Copilot and Claude SDKs.
> The isolated tests do not require provider accounts, API keys or CLI logins.

## 2. Find the component you want to change

Use the [Where to look](AGENTS.md#where-to-look) table to find the backend and
frontend files for your change. Isolated test suites are in `tests/`.

## 3. Run targeted tests

Run the smallest test command covering your change first, then run the full
suite for cross-cutting changes:

### Python tests (Linux and macOS)

```bash
# Single test file
.venv/bin/python -m unittest discover -s tests -p 'test_http_behavior.py'

# Full Python suite
.venv/bin/python -m unittest discover -s tests
```

On macOS, `test_install_linux.py` is expected to fail: the Linux scripts need GNU tools.

### JavaScript tests and syntax check

```bash
node tests/run_js_tests.js
node --check static/app.js
```

### Windows tests (PowerShell)

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\run_windows_tests.ps1
```

### Whitespace and line-ending check

`app.py`, `static/app.js`, `static/index.html`, `README.md`, `README-it.md`,
and `docs/` use CRLF line endings; preserve them. Check your diff with:

```bash
git -c core.whitespace=cr-at-eol diff --check
```

## 4. Conventions for changes

Follow the [project conventions](AGENTS.md#constraints-and-conventions).
Use synthetic data in tests, fixtures, and PRs. Do not include credentials,
identifying details such as real hostnames, or native session transcripts.

## 5. Submit a pull request

1. Create a feature branch from the default branch.
2. Make your changes and run the relevant test suites above.
3. Verify `git status --short` and `git -c core.whitespace=cr-at-eol diff --check`.
4. Open a pull request describing what changed and which test commands passed.

Bureau does not run GitHub Actions on pull requests or releases. Report the
platform you tested and any checks you could not run. Maintainers review
external changes before running them. Authenticated smoke tests on Linux and
Windows are reserved for the reviewed release candidate.
