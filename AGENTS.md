# Operational Instructions for Development Agents

Bureau: personal control plane for coding agents, accessible from the browser,
supporting GitHub Copilot via SDK, Copilot Studio, Claude via Claude Agent SDK,
Codex CLI via app-server, and Antigravity CLI via ACP, with a vanilla frontend
and private LAN access.
Single user, private network, no SLA. This file is the canonical source; other
documents are opened only when the task touches them, and a link does not load
their contents.

## Before Implementing

- Run `git status --short`; read relevant code, tests, and diffs. Preserve
  pre-existing changes, even in files you update.
- Never run system Python: for every Python command, explicitly use
  `.venv/bin/python` (on Windows `.venv\Scripts\python.exe`). If the
  virtualenv is unavailable, stop and ask for guidance.
- The repository takes precedence over prior descriptions and conversations:
  code, configuration, Git, and actual test results are authoritative. A missing
  feature is not authorized work, and a proposal is not a decision.

## Where to Look

| Topic | Backend | Frontend (`static/`) |
| --- | --- | --- |
| Startup and TLS | `app.py`, `bureau/web/app.py` (lifespan), `bureau/services/tls.py` (Uvicorn) | `pwa.js`, `service-worker.js` |
| Login and session | `bureau/web/app.py` (middleware and cookie), `bureau/web/runtime.py`: `authorize`, `login` | `login.js` |
| Language and catalogs | `bureau/services/locales.py`, `bureau/locales/`, `providers/*/locales/` | `i18n-bootstrap.js`, `data-i18n` |
| Schema, migrations, recovery | `bureau/core/db.py`, `bureau/core/migrations.py`; factory in `bureau/web/app.py` | — |
| Native Copilot history | `providers/copilot/history.py`, adapters in `providers/` | `openChat`, `renderChatMessages` |
| Sidebar, list, and folders | `bureau/web/runtime.py`: `/api/chats`, services in `bureau/core/` | `renderChatList`, `setChatListView` |
| Search across chats | `bureau/services/chat_search.py` | `modules/chat-search.js` |
| Scheduled tasks | `bureau/services/scheduled_tasks.py`, routes in `bureau/web/runtime.py` | `modules/scheduled-tasks.js` |
| Copilot SDK turn | `providers/copilot/`, `bureau/core/jobs.py` | `modules/chat-submit.js`, `job-controller.js`, `job-progress.js` |
| Claude provider | `providers/claude/`, adapters in `providers/` | as above |
| Codex provider | `providers/codex/`, adapters in `providers/` | as above |
| Antigravity provider | `providers/antigravity/`, adapters in `providers/` | as above |
| Copilot Studio provider | `providers/studio/`, Direct Line in `bureau/services/` | as above |
| Jobs, queue, steering, abort | `bureau/core/jobs.py`, `bureau/core/job_events.py`, routes in `bureau/web/runtime.py` | `modules/job-*.js`, `chat-status.js` |
| Interactive SDK prompts | `providers/copilot/interactions.py`, `bureau/core/jobs.py` | `modules/job-interactions.js` |
| SDK Rewind | `bureau/core/rewind.py`, routes in `bureau/web/runtime.py` | `showChatRewindDialog`, `submitChatRewind` |
| Usage, credits, cache | `bureau/services/usage_statistics.py`, routes in `bureau/web/runtime.py` | `formatChatUsage`, `attachMetadataPopover` |
| Statistics | `bureau/services/usage_statistics.py`, routes in `bureau/web/runtime.py` | `modules/statistics.js` |
| Slash commands, `/cwd`, `/git` | routes in `bureau/web/runtime.py`, services in `bureau/services/` | `updateSlashSuggestions`, `sendCommand` |
| MCP, skills, plugins | routes and helpers in `bureau/web/runtime.py`, `providers/` | `renderMcpServers`, `loadSkills` |
| Images and `web_fetch` previews | `bureau/web/runtime.py`, `web_fetch_images.py` | `renderMarkdown`, `imageUrl` |
| Markdown, messages, Thought | — | `modules/markdown.js`, `message-renderer.js`, `job-progress.js` |
| Guide and tour | — | `modules/guided-tour.js`, `index.html` |
| Settings and restart | routes in `bureau/web/runtime.py`, services in `bureau/services/` | `modules/settings-index.js`, `showSettings` |
| Release updates | `service_updates.py`, `bureau/services/service_control.py`, `utilities/update_release.py` | `modules/service-updates.js` |
| Temporary root access | `bureau/services/root_access.py`, `windows_root_access.py`, `root_helper.py`, route in `bureau/web/runtime.py` | `modules/root-access.js` |
| Versions and compatibility | `bureau/services/versions.py`, routes in `bureau/web/runtime.py` | `loadVersions` |
| API error codes | `bureau/web/error_codes.py`, hooks in `bureau/web/runtime.py` | existing error handling |

Non-obvious constraints and technical decisions: [ARCHITECTURE](docs/ARCHITECTURE.md).
Verification commands and precautions: [TESTING](docs/TESTING.md).
Installation, configuration, and usage: [guide](docs/guide/README.md).

## Constraints and Conventions

- Keep changes scoped to the request or active plan phase, without unrelated
  refactorings or fixes.
- Leave editorial choices to the user: do not add unrequested UI copy,
  explanatory text, or success confirmations. Ask before making substantive
  editorial additions; retain necessary labels, errors, safety information,
  and accessible feedback.
- Language: code, identifiers, comments, and docstrings in English.
  Public user guides (`README.md`, `CONTRIBUTING.md`, `SECURITY.md`,
  `CHANGELOG.md`, `docs/guide/`) in English, with `README-it.md` and
  `docs/guide/README-it.md` kept in sync in Italian;
  internal development docs (the rest of `docs/`) in Italian, except
  `docs/awareness.md`, which agents read after `/badge`, in English. Every new Bureau UI text
  uses a catalog key with translations in at least Italian and English; do not
  translate external outputs and diagnostics.
- Backend in `app.py`, side modules, `providers/`, and `bureau/`; UI in
  `static/`: no frontend framework, no bundler. ES entry in `static/app.js`,
  modules in `static/modules/`. Configuration is created once at bootstrap
  (`Config.from_environment()`) and passed to `create_app(config)` and
  components; modules must not re-read the environment to rebuild settings.
  Current layout in [module structure](docs/ARCHITECTURE.md#struttura-dei-moduli).
- Built-in providers are modules declared in `providers/registry.py`: shared
  runtime and UI use capabilities and contracts, never assume an SDK is
  present, and never branch on provider IDs. Bootstrap and statistics must
  remain usable if a module or its dependency is missing; selective
  requirements and installation are described in [ARCHITECTURE](docs/ARCHITECTURE.md)
  and the [guide](docs/guide/install.md).
- In chat responses, link resources served by Bureau using the instance's
  HTTPS hostname and port, never its IP address, and omit `/static/`.
  In documentation examples, use the placeholder `hostname`, not a real
  hostname or IP address: `static/mockup.html` becomes
  `https://hostname:7891/mockup.html`. For unserved files
  (such as `docs/ARCHITECTURE.md`) show the local path in code, without
  inventing a GitHub URL or `file://`. Normal relative Markdown links remain
  appropriate inside repository documents.
- Access the DB using the helpers in `bureau/core/db.py`; numbered migrations
  and startup recovery run during application lifespan startup, not when
  importing `app.py` or calling `create_app(config)`.
- Jobs and runtimes share the factory's async host; from sync threads use its
  bridge, on the loop use `await`. Do not block the loop with SQLite or other
  synchronous I/O: entire transactions and finite operations go on workers.
  Cancellation details and limits in [ARCHITECTURE](docs/ARCHITECTURE.md).
- In production Uvicorn owns the shared async loop: the runtime borrows it
  from lifespan without creating a second thread/loop. `TestClient` starts and
  closes lifespan in fixtures; HTTP parity tests also use a Uvicorn socket
  listener.
- History comes from native Copilot, Claude, and Codex sessions, not from the
  old `messages` table: do not reintroduce it. SQLite stores settings, jobs,
  and Auto provenance of replies; do not move the latter to browser storage.
  `chat_jobs` may hold progress text and results, but is not the history store.
- Not all native sessions are created by Bureau: they may come from the CLI or
  subagents. Do not move persistent data into the repository.
- Preserve authentication, validation, and JSON API errors with non-2xx status;
  errors during SSE or jobs have explicit events and states. Do not hide errors
  with silent fallbacks. Do not automatically retry prompt submissions, because
  they may execute actions.
- Before adding CLI features, check `copilot --help` (or `claude --help` and
  the installed Claude Agent SDK, or `codex --help` and app-server schemas),
  the configured binary, and up-to-date official documentation. Distinguish
  native features, Bureau-managed commands, translated prompts, and unsupported
  features.
- For screenshots and visual details, verify the element in code or data;
  distinguish facts from assumptions.
- Settings is an index with one page per topic: put each setting on the page of
  its topic, as a `data-settings-item` block with search keywords, and list it
  in `tests/test_settings_index.js`.
- Always add new Settings features at the bottom of their page, unless
  explicitly instructed otherwise by the user.
- `app.py`, `static/app.js`, `static/index.html`, `README.md`, `README-it.md`,
  and `docs/` use CRLF line endings: preserve them, otherwise the diff rewrites
  the entire file.
- When you need clarification from the user, invoke `ask_user` only once per
  turn. Never call `ask_user` in parallel. If you need multiple pieces of
  information, combine them into one question or ask them one at a time in
  separate turns.

## Verification and Wrap-Up

- For installation and service management, use the [service scripts](docs/guide/service.md).
  Set up the [test environment](CONTRIBUTING.md#1-set-up-a-test-environment) separately.
- Verification commands:
  `.venv/bin/python -m unittest discover -s tests`;
  `.venv/bin/python -m unittest discover -s tests -p 'test_http_behavior.py'`
  for HTTP parity over socket;
  `node tests/run_js_tests.js`; `node --check static/app.js`;
  `git -c core.whitespace=cr-at-eol diff --check`. Node scripts and factory/HTTP
  test instructions are in [TESTING](docs/TESTING.md).
  To update the dependency registry use `utilities/refresh-constraints.sh`.
  For Windows paths, processes, and PowerShell scripts, run
  `tests/run_windows_tests.ps1` on a real Windows host. No build, lint, or
  formatter tools are configured: do not invent commands.
- Run relevant tests; the full suite for cross-cutting changes. Report commands
  actually executed and real outcomes, including errors, blockers, and failed
  checks. Do not claim unverified successes.
- Deployment tests must stub privileged commands and service managers without
  falling back to host executables. A temporary checkout or home does not
  isolate systemd, launchd or Task Scheduler. Never run deployment smoke tests against
  the Bureau instance hosting the current session.
- Update documentation only when durable project knowledge changes, not on
  every edit: ARCHITECTURE for flows, constraints, and decisions; README /
  README-it.md for purpose and first steps; `docs/guide/` for installation and
  usage; TESTING for verification.
  Keep a single source for each detail and link to it from other files. No
  activity logs, handoff notes, or descriptions duplicating code and tests.
- Review the full diff, including new files, checking for contradictions,
  duplications, and unrelated changes; recheck Git status. Do not commit or
  push without an explicit request.
- After backend changes, tell the user to go to Settings and select Restart
  service, using the interface labels in the user's language (in Italian:
  "Vai in Impostazioni e seleziona Riavvia servizio"). Restart prerequisites
  and limits are in the [service guide](docs/guide/service.md).
