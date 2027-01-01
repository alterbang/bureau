# Architecture and technical decisions

[Leggi in italiano](ARCHITECTURE.md)

Bureau is the web control plane between your browser and provider runtimes.
Most run on the host computer; Copilot Studio is reached through Direct Line.
Bureau serves one person on a trusted LAN: it does not host the models,
isolate agent processes, or support public Internet exposure.
For installation and usage see the [guide](guide/README.md); for development
start with [CONTRIBUTING](../CONTRIBUTING.md), [AGENTS](../AGENTS.md), and
the [testing guide (Italian)](TESTING.md). Code and tests take precedence
over documentation.

## Contents

- [Overview and code map](#overview-and-code-map)
- [Startup, module layout, and concurrency](#module-structure) · [Localization](#localization)
- [Data and continuity](#data-and-continuity) · [Commands and session operations](#local-commands) · [Usage and statistics](#usage-and-statistics)
- [Submission, recovery, and permissions](#submission-recovery-and-permissions) · [Images and previews](#images-and-previews)
- [Providers: Copilot](#copilot-sdk-runner), [Claude](#claude-provider), [Codex](#codex-runner), [Antigravity](#antigravity-runner), [Copilot Studio](#copilot-studio-provider)
- [Security](#security-boundaries) · [Service and updates](#service-and-updates) · [TLS](#https-listener-and-certificates) · [Notifications](#web-push-notifications)

## Overview and code map

The browser runs JavaScript modules without a build step and talks to
FastAPI/Uvicorn over HTTPS. Chat requests reach the job runtime, which
delegates the turn to a provider adapter and publishes updates over SSE.
When the browser reopens a chat, it reloads history from the provider.
SQLite stores Bureau's operational state, not a second copy of native
transcripts.

| To change | Start here |
| --- | --- |
| Startup, HTTP, login, and access boundaries | [`app.py`](../app.py), [`bureau/web/app.py`](../bureau/web/app.py), [`runtime.py`](../bureau/web/runtime.py) |
| Submission, progress, and reconnection | [`chat-submit.js`](../static/modules/chat-submit.js), [`chat_submission.py`](../bureau/services/chat_submission.py), [`jobs.py`](../bureau/core/jobs.py), [`job_events.py`](../bureau/core/job_events.py), [`job-controller.js`](../static/modules/job-controller.js) |
| History and sidebar | [`chat_history.py`](../bureau/services/chat_history.py), [`chat_listing.py`](../bureau/services/chat_listing.py), adapters in [`providers/`](../providers/) |
| Provider-specific features | [`registry.py`](../providers/registry.py) for capabilities, then the provider's `integration.py`, `runtime.py`, `stream.py`, or `history.py` where present |
| Schema, transactions, and recovery | [`db.py`](../bureau/core/db.py), [`migrations.py`](../bureau/core/migrations.py) |
| Frontend, rendering, and catalogs | [`static/app.js`](../static/app.js), [`static/modules/`](../static/modules/), [`locales.py`](../bureau/services/locales.py) |
| Supervision, TLS, and releases | [`deploy/`](../deploy/), [`service_control.py`](../bureau/services/service_control.py), [`tls.py`](../bureau/services/tls.py), [`service_updates.py`](../service_updates.py) |

When changing Bureau, preserve these boundaries: use capabilities instead
of branching on provider IDs in shared code, keep SQLite and other
blocking I/O off the event loop, and never resend a prompt to recover
uncertain state. The following sections explain why and where the
provider-specific behavior lives.

## Module structure

### Components and dependencies

[`app.py`](../app.py) creates `Config` and the ASGI application, then starts
Uvicorn with TLS. Its exit status lets the supervisor relaunch the service
when the UI requests a restart. [`bureau/web/app.py`](../bureau/web/app.py)
defines `create_app(config)` and the FastAPI lifespan. `bureau/core/` owns
configuration, SQLite access, migrations, security, jobs, provider runtime
contracts, and rewind. `bureau/services/` contains application services.

The vanilla frontend uses ES modules, fetch, SSE, and Markdown.
`render_static_page` substitutes HTML-escaped `{{hostname}}` and returns
`Cache-Control: no-cache`. The sidebar and tour use `Bureau Logo Small.png`;
selecting the logo or Bureau name opens the localized introduction with
`Bureau Logo.png`.

[`requirements/base.txt`](../requirements/base.txt) contains shared
dependencies; `requirements/copilot.txt` and `requirements/claude.txt`
isolate optional SDKs. [`requirements.txt`](../requirements.txt) installs
the full set. [`constraints.txt`](../constraints.txt) records verified
versions; `utilities/refresh-constraints.sh` refreshes the registry.
FastAPI and Uvicorn serve HTTPS on Linux, macOS, and Windows; Werkzeug hashes and
verifies passwords. [`compatibility.json`](../compatibility.json) records
verified CLI versions. `/api/versions` compares detected CLI and SDK versions
with these references; mismatches are informational, not startup blockers.
Tests run on Linux, macOS, and Windows hosts, not in CI.

Copilot SDK starts the authenticated local CLI runtime; Claude Agent SDK
uses the local Claude Code CLI. Codex uses its app-server over stdio,
Antigravity runs `agy acp` over stdio, and Copilot Studio uses Direct Line
from the backend. Networking and the service manager are host concerns.

Text responses over 1 KiB use gzip only when accepted and smaller. Streaming,
SSE, and images including SVG are unchanged. `Vary: Accept-Encoding` also
applies to uncompressed variants and static 304 responses; compressed
responses do not reuse the original variant's ETag.

### Configuration, lifespan, and I/O

`Config.from_environment()` builds immutable settings at bootstrap,
including an immutable copy of the environment needed by child processes.
Components receive `Config`; they do not rebuild paths or binary settings
from the environment. Importing `app.py` does not open the database or create
files. Lifespan starts the runtime, runs numbered transactional migrations
using `PRAGMA user_version`, and runs startup recovery at each start.

Uvicorn owns the event loop. FastAPI lifespan borrows it; production does not
start a second loop or thread to host jobs. Windows uses a
`ProactorEventLoop` for subprocess pipes. Synchronous route workers use the
host bridge; code already on the loop uses `await`. Shutdown waits for
in-flight request workers, closes jobs before provider adapters, and leaves
loop and executor shutdown to Uvicorn.

Use the SQLite helpers in `bureau/core/db.py`, which sets WAL and
`busy_timeout`. On the loop, `db.run_async()` places a whole finite unit of
work on a worker, opening and closing the connection in that worker. Never
carry a transaction (including `BEGIN IMMEDIATE`), a connection, or a cursor
across an `await`. Cancelling the wait does not undo a commit already in
progress: reconcile from the database, do not repeat the operation.
Blocking HTTP, push, and heavy filesystem work also belong on workers.

### Web, providers, and tests

`bureau/web/runtime.py` registers FastAPI routes and keeps per-instance
services in application state. ASGI middleware handles sessions,
authentication, and logging. OpenAPI, Swagger, and ReDoc are disabled.
Preserve non-2xx JSON errors at the HTTP boundary and explicit error events
and states for jobs and SSE.

`providers/registry.py` declares the built-in providers; there is no
auto-discovery. `/api/providers` exposes the catalog and its capabilities.
Shared routes and UI use those capabilities for models, modes, settings,
and actions. Adapters keep provider operations separate; Codex and
Antigravity share `providers/jsonrpc.py`. An absent module or SDK makes
that provider unavailable without preventing startup, erasing its sessions
or preferences, or breaking statistics for other providers.

Settings is an index (`static/modules/settings-index.js`) with eight pages in
`index.html`. Each setting is a `data-settings-item` block with a title and
keywords: search reads these blocks, not a separate list. Modules write their
page's state to the index through `onSummary`. Index and page share the central
panel next to the sidebar; when there is no room for both, one shows at a time.

Tests create isolated apps with temporary configuration. `TestClient`
drives lifespan for route tests; HTTP behavior tests use a real local
Uvicorn listener, including HTTPS. Service and adapter tests inject
dependencies; checks with real provider runtimes are opt-in. See
[TESTING](TESTING.md) for commands and precautions. Components receive the
runtime logger or use `logging.getLogger(__name__)`; tests should import
third-party symbols from their source libraries, not from `app.py`.

The Python logging level is persisted in `bureau_settings` and applies
immediately: ERROR by default, with WARNING and INFO available.
`bureau.access` is independent of Uvicorn's access log and logs 4xx/5xx at
ERROR and other responses at INFO. This setting does not filter provider
output or supervisor logs.

## Localization

`bureau/services/locales.py` combines core and provider catalogs without
importing optional SDKs. The language is stored for the instance in
`bureau_settings`. The public catalog uses `Accept-Language` until the first
authenticated visit initializes the choice; changing it requires login.
Language responses are not cached.

Services emit serializable message keys and parameters; the HTTP boundary
resolves them in the current language. Persisted job results and progress
retain the markers, so switching language neither changes nor reruns a job.
Provider output and diagnostics are not translated. Bureau status messages
are projected into native histories without rewriting transcripts; unnamed
title keys stay in the UI. The backend localizes push payloads at delivery
time. `static/i18n-bootstrap.js` loads the catalog, applies declarative text,
and loads the ES entry point once. The public login page does not load the
private app. Node tests import `static/modules/` directly.

The guided tour runs in the authenticated UI. It stores only a first-run
marker in the browser and can be reopened from Guide in Settings. It
temporarily displays sections, positions its dialog near real controls,
and uses local examples when data is missing. It does not activate the
controls or create endpoints or streams, and restores the previous view
and focus on exit.

## Data and continuity

Bureau's data lives in `~/.bureau/` on Linux and macOS and `%LOCALAPPDATA%\Bureau` on
Windows. Copilot sessions, configuration, usage, and locks remain in
`~/.copilot/` (`%USERPROFILE%\.copilot` on Windows). Claude, Codex, and
Antigravity likewise own their native session history. Only Studio uses
Bureau-owned conversational history (`studio_messages`). History is not
converted between providers; changing providers starts a new chat.

New, imported and received chats start in Agent. Studio does not grant
access to local tools. Ask, where available, is a per-chat choice.
`GET /api/chats/<chat_id>` returns `X-Bureau-Provider` and `X-Bureau-Mode`
with the history so restoring a chat does not infer its mode from permissions
in a potentially unavailable chat list. Copy and rewind retain the source
chat’s mode.

`bureau.db` holds chat settings, `mcp_servers`, textual job results and
progress in `chat_jobs`, the sidebar index (`native_session_cache`), and
Auto model attribution (`auto_model_responses`). Auto attribution belongs
in SQLite so different browsers see the same provenance. The native
Copilot index reuses title, dates, and model until the size or mtime of
`events.jsonl` or `workspace.yaml` changes. `GET /api/chats` includes cwd
and the active `job_id`, allowing another tab or a reload to adopt the job.

`searchindex.db` is the searchable copy of titles, user messages, replies and
plans of the listed chats, in plain text and separate from `bureau.db`. It is
not a history source: it can be deleted while the service is stopped and is
rebuilt. `POST /api/chats/search` queries the index and, at most every 10
seconds, starts a thread that rereads only sessions whose `last_message_at`
changed; running chats already indexed wait for the job to end. Unreadable
chats are retried only after a change or a restart. The stored position is the
index in the `GET /api/chats/<chat_id>` response, which the frontend uses to
reach the message: when changing the history projection or the indexed roles,
increase `INDEX_VERSION`. The sidebar list and indexing share a lock, because
providers may keep a write transaction open while reading files.

Copilot lists native sessions with `list_sessions()` and reads
`session-state/<id>/events.jsonl` unless the transcript is missing or a
turn is active, in which case it uses `get_events()`. Sessions created
outside Bureau are resumed as native sessions. Titles remain in
`workspace.yaml` because the SDK does not expose rename. Deletion uses
`delete_session()`. Recheck native formats and protocols at upgrades.
`legacy_image_response_suffix` filters old image instructions on read only.

### Local commands

`/help`, `/cwd`, `/git`, and `/autoname` use `/api/command`.

Native provider commands reach the selector already filtered and ordered in
the `commands` field: from chat metadata after a turn, otherwise from the model
catalog. Claude's selection is in `providers/claude/commands.py`; `/clear` is
excluded because it changes the session ID and the turn would be rejected.

For GitHub Copilot, `GET /api/composer-commands` reads the SDK commands and the
enabled, invocable skills of the chat directory, even before the first turn.
`providers/copilot/commands.py` admits commands that return text or a prompt
managed by Bureau; subcommands that change settings, permissions or sessions
are excluded. Skills are checked again in the session before invocation. Local
output is transient; prompts returned by the SDK follow the normal turn, and
`/plan <prompt>` uses Bureau's approval without changing the chat's saved mode.

#### Session copy

Copy in the session menu opens a directory picker. For Copilot or Claude
it makes a native fork with independent history and a new working
directory, without sending a prompt or consuming credits for the copy.
Copilot uses the pinned SDK's experimental `client.rpc.sessions.fork`,
resumes only the copy, persists cwd with
`session.rpc.metadata.set_working_directory`, and detaches without
continuing pending work. Resume's `working_directory` option alone does
not update `workspace.yaml`. If the SDK rejects the title, a temporary
title is replaced with the original after detach. Runtime errors are
explicit; there is no history reconstruction or summary fallback. Auto
markers are copied, not jobs, queues, or usage.

#### Transfer between instances

`POST /api/chats/<id>/send` sends to `POST /api/chat-transfers`, authenticated
by a shared bearer token configured in Settings and encrypted under
`bureau_chat_transfer/`. Destination hostname and HTTPS port are separate;
the default destination port is `7891` regardless of the sender's port.
The sender does **not** verify the destination certificate or hostname,
because each instance can have its own local CA. The token authenticates
the sender only: an impostor could intercept the token and history. Use it
only on a trusted private network. Other HTTPS connections are unaffected.

The sender creates a temporary native fork and sends only the Copilot
`events.jsonl` or Claude JSONL as binary gzip (protocol 3, with the sender
hostname in a separate metadata header), then removes the fork. The
receiver limits the compressed body to 51 MiB and the expanded transcript
to 50 MiB, creates a new chat rooted at `bureau@<sender-hostname>` in the
Bureau data directory, and applies default permissions. For Copilot it
reconstructs the native workspace metadata needed for resume. The receive
transaction also advances a persistent revision. Open pages poll the
revision and refresh the sidebar only when it changes, without reloading
the current chat. Files, attachments, settings, jobs, and usage do not
transfer. Both versions must support protocol 3 and compatible transcripts.

#### Titles and working directories

Settings allows any enabled provider to generate titles, commit messages,
and release notes. Each request uses a separate conversation. Claude disables
persistence, Codex uses an ephemeral thread, and Studio uses a temporary
Direct Line conversation. Copilot and Antigravity delete the native session
after each request, even on failure; an abrupt shutdown may leave it in
native history. The service-task language can be selected independently of the
interface and also applies to revisions. Without an explicit selection, titles
and commits follow the interface language and releases use English.

`/autoname` sends at most the last 24 text messages and 12,000 characters
to the selected provider and applies only the returned title to the original chat.

`/cwd` sets `working_directory` if the provider allows it. With no
argument it opens a picker rooted at Home, the service directory, or the
chat directory. If the chat cannot change directory (`can_change` from
`/api/directories`), the picker opens a new chat in the chosen one with the same
provider. If no chat is active or pending, the UI creates one for
the selected provider if it supports working directories.
`POST /api/new-chat` stores cwd immediately in `chats`, inheriting it from
`source_chat_id` when available and otherwise using the service directory.
The response lets the UI show cwd before the first prompt. Unstarted
Copilot chats are not listed because the sidebar uses native sessions.

#### Scheduled tasks

Lifespan starts a check every 20 seconds on the shared loop; SQLite and
submissions stay on a worker. A due task is claimed by updating `next_run_at`
before it starts, then creates a chat and submits to it with the same services
as the routes, outside an HTTP request. Times are the host's local time. If the
service was down, one run is caught up within seven days; if the previous run is
still in progress, the new one is recorded as skipped. The outcome is the job's;
`scheduled_runs` only adds failures to start and keeps the last 50 runs. Modes
that ask for approval wait for the user as in any chat.

#### Separate worktrees

`/api/new-chat` with `worktree: true` creates a worktree from the `HEAD` of the
requested directory, in `worktrees/<repository>/chat-<id>` of the profile and on
branch `bureau/chat-<id>`; uncommitted changes and ignored files stay in the
source checkout. The `worktrees` table links it to the source directory, used to
group the chat in the sidebar. Deleting the last chat removes the worktree with
`git worktree remove` without `--force`, only if `git status` is empty; the branch
is deleted with `git branch -d`, so unmerged commits remain. Git-ignored files in
the worktree are lost. The next creation removes clean worktrees of chats that
were never started and are more than a day old.

#### Git and publishing releases

`/git` finds the repository from the chat directory and runs Git with
separate arguments, no shell, a timeout, and no interactive prompts.
The inspector refreshes status on open, after jobs, Git commands, and
directory changes, including individual untracked files.
Pull, branch switching, and branch deletion reject a dirty worktree or
active Bureau jobs or native sessions in that repository. Each provider
reports sessions started outside Bureau through the optional
`active_directories` operation, currently only Copilot. A failed check blocks
only that provider's chats; for the others it is logged. Branch deletion uses
Git's safe delete.

Commit asks whether to use only existing staged changes when present;
otherwise it runs `git add .`. Without a subject, the `/autoname` runner
gets the staged diff; beyond
100 kB it receives a summary and excerpt. Neither titles nor commit subject
requests enter Bureau history. Studio can use its configured actions;
Bureau does not measure its usage for these requests.

Before commit, pull, or push, Bureau switches the `github.com` account in
`gh` to the remote owner when applicable. Push selection checks
`branch.<name>.pushRemote`, `remote.pushDefault`, `branch.<name>.remote`,
then `origin` or the sole remote, using rewritten push URLs. Pull uses
`branch.<name>.remote` and fetch URLs. Multiple GitHub owners are ambiguous.
Non-GitHub or absent remotes do not switch accounts. If the owner is not
authenticated, Bureau uses the configured default account if present.
Missing login, switch failures, or an overriding environment token block
the operation; a failed commit leaves changes staged. A switch is reported
even if Git later fails. A global lock covers Bureau requests, not
external processes. It changes neither the Git author nor HTTPS helper or
SSH credentials; Git must already use `gh` credentials for this to affect
HTTPS pushes.

`/git release [version]` uses the specified stable version, with or without a
`v` prefix, or proposes the next patch above the highest stable local or remote
tag, or `v0.1.0`. It generates Markdown in the service-task language from commit messages
since the latest stable tag using the provider configured for
commit messages; generation uses that provider's credits. The text is shown
in chat with OK and Cancel; the composer requests revisions, each requiring a
new provider call. The proposal lasts for the page session and requires a new
confirmation after each revision. Repository, branch, commit, worktree, and tags are
checked before and after confirmation. The branch must already exist on
`origin`, and the service needs Git and `gh` write credentials. It creates an
annotated tag and stable release without overwriting tags. Failure after tag
creation requires inspection, not automatic cleanup or retry.

## Usage and statistics

Copilot credits come from read-only `session-store.db`, not ephemeral
`assistant.usage` events. Bureau groups usage between user timestamps and
displays the cost on the turn's last answer. Missing data does not mean
zero. `attach_message_usage()` computes the weighted input-cache share,
`100 * SUM(cache_read_tokens) / SUM(input_tokens)`, over
`assistant_usage_events` including tools and subagents. It is not a mean
of per-call rates or money saved. All rows need valid counters and the
denominator must be positive. Legacy schemas without cache columns still
show credits. `session.usage_info` supplies live context counts. Before
disconnecting, Copilot reads `metadata.context_info`, separating MCP tools
from the tool total. If unavailable, the last valid counts from the turn
remain. The `context_usage` capability exposes this in-memory snapshot via
`GET /api/chats/<id>/usage-status` without resuming the session.

`GET /api/statistics/local` groups retained events by `created_at` in the
server's IANA time zone, summing integer `total_nano_aiu` and converting to
AI Credits at the API boundary. Fields missing from any row stay null;
missing models have their own unavailable bucket. Zero means no retained
record, not zero consumption. Results and the prices catalog are cached
in memory for 60 seconds. Missing databases, incompatible schemas, and
read errors return non-2xx JSON rather than fabricated zeros.

`GET /api/statistics/account` fetches the authenticated Copilot account's
`account.getQuota` snapshots: request quotas, not AI Credit allotments.
Only finite positive quotas yield a used percentage and remainder;
renewal and overage are separate from local usage. `models.list` reports
current prices, not historical costs. Optional SDK session details resume
only the requested idle session, without transcript repair or
`continue_pending_work`; uninitialized context stays unavailable without
an initialization prompt. Codex `/api/statistics/codex/account` delegates
to `account/usage/read`: historical and daily token activity, not cost or
remaining quota.

## Submission, recovery, and permissions

The frontend posts FormData to `/api/chat/stream` with `async=true` and a
UUID `request_id`. The backend records a job, returns `202`, and starts a
task. The same ID recovers the existing job rather than duplicating it.
A SQLite index limits each chat to one active job; different chats can run
in parallel. A page shares one authenticated SSE connection
(`/api/chat/events`) across its chats. The UI reloads native history when
the job ends. `sessionStorage` stores only the tab's known jobs and minimal
UI state, never partial response text.

Each app owns an in-memory hub with a generation/sequence cursor and a
bounded replay of 512 events and 4 MB. A snapshot captures its cursor
before reading, coordinated with state publication without blocking the
provider. `Last-Event-ID` enables resume; a stale cursor, overflow, or a
new process requires resynchronization via GET. Normal operation needs no
polling. The same stream announces chats received from another Bureau with
`chats`; the revision in each snapshot recovers those received while the
stream was closed. On errors, the browser reconciles known jobs and retries the
stream every five seconds for five attempts, then every thirty seconds
while disconnected. Returning online or to the foreground also reconciles
and reopens it. A reopened stream receives a snapshot, and known jobs are
reconciled by GET. Connection errors stay visible; expired sessions go
back to login. Neither recovery nor reconnection resends prompts.
HTTP/1.1 connections are shared across tabs on the same origin.

Jobs survive browser disconnection, not the Bureau process. Startup marks
jobs owned by inactive PIDs as failed; it never resubmits them. The direct
SSE variant without `async=true` instead ends the runner when the stream
closes.

Copilot Ask excludes operational tools; Agent grants permissions in
interactive mode and Autopilot in autonomous mode. These modes delegate to
the runtime, not to a sandbox. `chats.mode` persists the mode. Plan approval
(`pending_plan`, `/api/chat/plan/*`) is not per-operation authorization.
Claude also supports Plan. The `plan` history role is a projection, not an
approval ledger.

Copilot's SDK receives enabled MCP servers via `mcp_servers` (stdio or
Streamable HTTP; HTTPS except loopback). Agent and Autopilot use all
enabled servers unless `#server-name` narrows the turn; Ask and Studio
exclude them. Skills and plugins are native CLI settings, verified by
reading them back, subject to repository policy. Browser activity, tool,
and Thought visibility settings use CSS and `localStorage` only.

## Images and previews

### Image generation

`image_generation` is separate from `images` (attachments). Generating
images uses the normal chat turn. Copilot enables `tools.image_generation`
on create and resume with full permissions outside plan mode; Codex
exposes `imageGeneration`, and Antigravity supplies ACP image blocks.
Adapters normalize native output into `tool.image` and `image` messages
with `generation` metadata, without sending binaries in progress events.
[`GeneratedImages`](../bureau/services/generated_images.py) stores derived
PNG, JPEG, or WebP copies up to 32 MiB in `generated-images/<chat>`.
The authenticated `images/generated-<sha256>.<ext>` route also accepts
`?download=1`. Native history can rebuild the cache; deleting the chat
from Bureau removes the copies.

`/badge`, or its synonym `/bureau`, uses the chat route without text or
attachments. The native message holds a short introduction and the path of
`docs/awareness.md`. Native history is untouched: the HTTP response maps it back
to `/badge`, which the interface shows as an illustration. It avoids the system prompt, which would weigh on every session and
stay recorded when resuming from the CLI. It requires the `working_directory`
capability, meaning an agent on this host.
When `/badge` opens the chat, `chats.pending_title` waits for the next message:
its start becomes the title when that turn ends, without a model call. A manual
rename or `/autoname` cancels it. This applies to providers with `rename`.

`/image` uses the chat route, not `/api/command`. It adds generation
instructions to the native prompt, hides them in history, and rejects a
text-only result without a generated `tool.image`. Only Copilot declares
`image_generation_quality`: its SDK hook sets the native tool option and
checks the result. Codex and Antigravity translate the level into prompt
guidance, not confirmed native quality metadata.

### Local images

The renderer converts `file:///` Markdown images, and Windows paths written as
`/C:/...`, to the authenticated
`/api/local-image` endpoint. It reads local raster images up to 32 MiB with
matching extensions and signatures, rejecting symlinks, UNC paths, SVG
and active content. Responses use `private, no-store`, `nosniff` and a sandbox
CSP. Authenticated users can read images accessible to the service; files must
remain at their original path and no temporary copy is created.

### web_fetch previews

[`WebFetchImages`](../web_fetch_images.py) correlates start and successful
completion of `web_fetch` and displays static SVGs as separate images,
including live previews. Contiguous raw fragments (`start_index`) of the
same URL and turn can be reassembled without gaps up to 1 MiB. Active XML
constructs, elements or attributes, and external references are rejected.
The authenticated `images/web-fetch-<sha256>.svg` endpoint rebuilds the
image from native events without caching, fetching again, or editing the
transcript. It returns `nosniff`, `private, no-store`, and CSP
`default-src 'none'; sandbox`. Arbitrary SVGs in `files/` remain forbidden.

## Provider runtimes

### Antigravity runner

`AntigravityManager` starts `agy acp` over stdio for sessions, models,
streaming, and cancellation. No Python SDK is required. The sidebar
imports native sessions; history uses `session/load` in a separate
process so it does not disturb an active turn. Deletion uses
`agy conversations clean` for the selected ID. Do not open the same
session in the CLI and Bureau at the same time.

Only Agent is available. Bureau automatically selects an ACP `allow_once`
option for permission requests, including commands and writes, and stops
if it sees no recognized option. Native policies still apply. MCP and
customizations follow the CLI configuration. The catalog comes from an
ACP session and is not proof of account access. The current Antigravity
model choice leaves the runtime's selection unchanged, even after an
explicit choice.

Cancellation is confirmed only by `cancelled`; uncertain results block
further sends to that session until restart. Bureau does not retry
prompts. Text and images are supported. ACP supplies context
(`usage_update`), turn usage (`session/prompt`), and the active model for
the current model choice. Where native transcript turns match
`session/load`, history adds timestamps, model, and cache share
(`cache_read / (input + cache_read)`). There are no credits or costs,
rename, rewind, copy with history, queueing, steering, or usage statistics.

### Codex runner

`CodexManager` runs the official
[`app-server`](https://developers.openai.com/codex/app-server/) via
JSON-RPC over stdio: no extra port, Python SDK, or intermediary shell.
The asyncio subprocess transport initializes once, separates replies
from session events, reads concurrently, and serializes writes. EOF and
crashes release waiters. The interface remains experimental; protocol
errors are explicit and prompts are not retried. See
[`compatibility.json`](../compatibility.json) for the verified CLI version.

`thread/start` supplies the native ID when a new chat is created.
`thread/resume` loads threads unknown to the running process.
`thread/turns/list` yields paginated history with full items, without parsing
internal files or duplicating history into SQLite. `thread/list` includes
CLI, exec, and editor sessions but excludes subagent sessions. Empty
threads are not yet materialized and must be recreated after restart.
Rename and delete use native APIs; `/cwd`, `/git`, and `/autoname` share
Bureau workflows. `model/list` is independent of Copilot; internal `auto`
means the runtime default, not multimodel selection or Fusion.

Ask uses `read-only`: it can read files and run tools, unlike Copilot Ask.
Agent uses `danger-full-access`, with no sandbox. Both use
`approvalPolicy=never`. The separate `on_request` mode combines `read-only`
with `approvalPolicy=on-request`. Native approvals and questions use job
interactions without blocking the JSON-RPC reader. For questions outside Plan,
Bureau enables `features.default_mode_request_user_input` on chat threads, not
globally or for service prompts. The CLI still marks this flag as under
development. MCP, skills, plugins,
and instructions come from native Codex configuration; Copilot settings
and `#server` selection do not apply. Configured MCP servers and hooks
must still be trusted.

Text deltas, tool activity, and reasoning summaries feed the shared job
runtime. Stop sends `turn/interrupt`; only an `interrupted`
`turn/completed` confirms it. Timeout or disconnect leaves an uncertain
turn and blocks subsequent sends to the session until restart. Text and
images are supported; uploads are temporary, not an attachment archive.

Steering sends `turn/steer` with the expected turn and a `clientUserMessageId`
to identify the message in history. Bureau uses its own `chat_queue`, not the
experimental CLI queue. Copy and rewind use `thread/fork`. Since `lastTurnId`
is inclusive, rewind forks through the preceding turn. Neither the first turn
nor steers are rewind points. Files and the original thread are unchanged.

`model/list` supplies reasoning levels. `thread/tokenUsage/updated` separates
the last model call from cumulative totals. Context stays in memory; job
results associate turn usage with the last reply by native turn ID.
`account/rateLimits/read` is separate from global account usage. History
restores activity previews and available reasoning summaries, not full tool
outputs or temporary uploads. Plan, Autopilot, Fusion and Copilot credits
are not available.

### Copilot SDK runner

The SDK is required for GitHub Copilot, not Copilot Studio. Availability
checks the package and CLI version. The client checks protocol version 4
at startup without sending a prompt. To inspect the service binary's
version, use `copilot --no-auto-update --version` with the same binary:
an interactive CLI may select a newer cached build. The runtime binary
version is not pinned.

`chat_jobs.runner` distinguishes the five runners. Copilot uses
`provider = 'copilot'`; `cli` is an accepted legacy input alias and is
converted in migrations. The sidebar queries the native profile once.
Transfer protocol `cli` identifies Copilot history, not a second runner.

#### Copilot SDK details

The model selector uses `/api/command` with `/model`, calls `list_models()`,
validates and deduplicates IDs in runtime order, adds Auto if missing,
and surfaces catalog failures. A listed model need not be available to
the account or within quota.

**Fusion.** Tiers come from `session.rpc.model.list().auto`. The
`GET /api/copilot/auto-tiers` endpoint creates and deletes a temporary
tool-free session and caches its catalog for ten minutes. Fusion (Auto)
and Fusion High (Auto) both send `auto`; High resolves to an ID from the
catalog. Internal `DYNAMIC_AUTO_TIERS` and `HYDRAFUSION_PLAN_V2` flags are
needed. An unavailable catalog returns 503; `session.auto_tier_switch_failed`
fails the turn rather than running at the old tier. `chats.auto_tier` is
`NULL` if never selected (no flags), `""` to return to the default, or a
tier ID applied with `set_auto_tier` before each turn. The chat stays
`auto` for the conversation.

**Reasoning.** Only advertised `supported_reasoning_efforts` are selectable
and accepted. Auto is managed by Fusion. `chats.reasoning_effort` is
passed on create/resume only for explicit models. When resuming Auto,
Bureau clears any retained effort with `session.model.switchTo` and
`reasoningEffort: null` using raw RPC, because the SDK wrapper omits nulls.
This happens before applying the tier.

**Lifecycle.** `CopilotConnection` lazily starts a client and stdio
runtime on the shared loop, with shared busy, interaction, and blocked
session state. `bureau-sdk.lock` prevents multiple owners of the same
profile. Each turn creates or resumes and then disconnects; a native CLI
session without a `chats` row is resumed, not created. Resume does not
repair transcripts or continue pending work. Permissions and modes are
applied via RPC before sending. Ask exposes only `ask_user` in async jobs.
Autopilot uses `SessionMode.AUTOPILOT`: intermediate idle does not end the
turn; `session.task_complete` does. `autopilot_continuation_limit` and
`session.autopilot_stopped` end it in error with the reason, without
aborting or advancing the queue. They do not prove that the runtime's
background activities are idle. Create and resume pass
`config_directory`, `enable_config_discovery=True`, and `enable_skills=True`
to match CLI skill loading. Direct SSE disconnect or timeout aborts and
detaches; unconfirmed cleanup blocks SDK sends until restart. The
service closes the manager on shutdown. Skills and plugins still use CLI
APIs because the SDK does not expose equivalent operations.

**Events and history.** Deltas, tools, errors, and messages are normalized
to the job contract. `agentId` events are excluded from replies and
history; timestamps are UTC milliseconds to match Auto markers. History
projects `user.message`, `assistant.message`, `session.task_complete`,
and textual `session.info`, `session.warning`, and `session.error`;
other `session.*` events are lifecycle or telemetry. `tool.execution_start`
becomes an activity panel with names, titles, and text previews, without
completion, headers, or opaque arguments. Updating progress does not jump
the scroll position. Thought renders detailed reasoning summaries from
`assistant.reasoning` and `assistant.message.reasoningText`, deduplicated
and grouped as consecutive sections using the safe Markdown renderer.
Bureau does not create its own reasoning summaries.

#### Interactive SDK questions

Only async jobs are interactive. `on_user_input_request` waits on
futures on the shared loop; `job_interactions` stores operational IDs,
generation, payload, state, response, expiry, and delivery data, removed
with the chat. SQLite work stays on workers and no transaction waits for
an answer. The job still has `status=running` with
`phase=waiting_for_user` or `delivering_response`, preserving uniqueness
and mutation guards. UI questions stay in the originating chat and use
`textContent`, with no browser persistence.

`POST /api/chat/jobs/<job_id>/interactions/<id>/resolve` requires login,
JSON, and `X-Bureau-Request: 1`; it rejects a mismatched Origin or
`Sec-Fetch-Site: cross-site`. A conditional update accepts the first
answer. Repeating it is idempotent; changing it returns 409. Invalid,
missing, and expired requests return 400, 404, and 410 respectively.
A lost runtime returns 409 (`runtime_lost`); uncertain delivery returns
503 (`delivery_uncertain`) without retry.

The normal state path is `pending -> resolving -> resolved`; alternatives
are `expired`, `cancelled`, and `interrupted` (undelivered when the turn
ends). `delivered_at` records an attempt, not an ACK. Only
`user_input.completed` confirms delivery; ending without it is an error.
An uncorrelatable SDK ID prevents the question. A manager generation
change invalidates pending requests even if the PID is reused. Callbacks
do not survive restart.

History renders actual `ask_user` questions and matching answers separately
from tool activity, not as user turns or rewind points. The native
error text “The user was unable to respond due to an error” is an error
even with `success=true`. Native aborts and cancelled Fusion phases show
their reasons; a cancelled phase does not imply the whole turn failed.
Bureau adds timeout detail only when it can match the abort to the stored
job by message ID. Async Copilot jobs have no overall deadline; successful
ones finish on idle or, in Autopilot, `session.task_complete`. Human waits
are limited to 15 minutes per question and 30 per job, measured using a
monotonic clock without adding overlapping waits.

#### SDK rewind

Local Copilot sessions use `history.list_rewind_points`, `preview_rewind`,
and `rewind`. A rewind point is the native `user.message` event UUID,
not the message ID, timestamp, or UI index; Autopilot continuations are
excluded. File tracking is enabled on create/resume; preview only includes
changes the SDK declares restorable.

`chat_rewind_previews` stores expiring opaque revisions and point/preview
digests; `chat_rewind_operations` stores metadata, minimal results, and
usage fingerprints. Same operation ID and payload return the recorded
state; a different payload conflicts. Mutations use the same request
token and Origin/Sec-Fetch checks as interactions. A per-chat lock
serializes mutations, and a marker covers direct SSE. Active jobs,
pending questions or steering, pending plans, and nonterminal queue
entries (including paused) block rewind. A repository lock coordinates
restore with mutating Git commands. Bureau never rewrites native history
directly.

Outcomes are `succeeded`, `partial`, `failed`, and `uncertain`. History is
considered truncated only if the boundary event is absent after the call;
partial outcomes distinguish truncation from skipped files. The browser
recovers the same operation ID, without rerunning it. A `running` record
from another instance becomes `uncertain` based on instance ID, not PID.
Uncertain operations block new mutations and service restart. A chat with
no remaining messages still exists. `session-store.db` stays read-only:
row IDs and fingerprints in `chat_rewind_operations` keep removed turn
usage from shifting to the last visible turn. If truncation is not
confirmed, usage stays attached to the original turn.

#### SDK cancellation, steering, and queue

`POST /api/chat/jobs/<id>/abort` is idempotent and reports `requested`,
`confirmed`, or `uncertain`. Only `session.idle` with `aborted=true`
confirms a stop. A timeout or unreconciled cleanup blocks the session until
restart. `cancelled` preserves progress and history, does not undo tool
effects, and cancels pending questions and undelivered queue entries.

`POST /api/chat/jobs/<id>/steer` sends `mode="immediate"` with a stable
client ID stored in `job_steers`. Acceptance requires observing the SDK
message followed by idle; turn completion waits for accepted steering.
The UI shows the user message after acknowledgment and deduplicates it
by SDK ID against native history. Steering and queueing are text only,
require the mutation token, and are disabled during questions or plans.

`chat_queue` stores client ID, text, settings snapshot, monotonic unique
per-chat sequence (FIFO even at equal timestamps), and state. Insertion and
dispatch use `BEGIN IMMEDIATE`; at most five undelivered entries per chat.
Only confirmed success dispatches the next job. On restart, `queued`
becomes `paused` and `dispatching` becomes `uncertain`; resume is explicit.
The usual path is `queued -> dispatching -> sent -> completed`, with
`cancelled`, `failed`, `uncertain`, and `paused` as alternatives.
`GET /api/chats/<id>/queue` restores the queue after reload.

Claude shares `chat_queue` and the dispatcher through the `queue` capability:
its module builds the snapshot (`queue_settings`) and the request
(`queued_request`), and the prompt echo marks the entry `sent`. A pending plan
holds the queue until it is cancelled or the approved turn completes.

### Claude provider

`chats.provider = 'claude'` identifies Claude chats, which never fall back
to Copilot. `ClaudeSdkManager` uses the shared loop and its own generation
for `refresh_job`. Each turn opens and closes one `ClaudeSDKClient` (a CLI
process). The chat ID is the native session ID: `session_id` for the first
turn and `resume` afterward. An `init` with a different ID is an error.
Only async jobs are supported.

The SDK loads user, project, and local `setting_sources` and requests
adaptive reasoning summaries. Ask uses `tools=[]` with `dontAsk`; Agent
uses `bypassPermissions`; Autopilot is rejected. Plan uses the native mode
with only read/search tools and no MCP or plan-exit tools. Bureau holds the
final answer for approval; approval resumes in Agent, while cancellation
releases the chat without executing the plan. Agent permission grants
remain automatic. Outside Plan, Bureau translates MCP to stdio or HTTP
without the HTTP `tools` filter.

`StreamEvent` supplies text and thought deltas. `ThinkingBlock` becomes
`assistant.reasoning` with ID `<message_id>-thinking`, and `ToolUseBlock`
becomes `tool.execution_start`. Subagent messages with
`parent_tool_use_id` are excluded. `ResultMessage` ends the turn:
`aborted_streaming` or `aborted_tools` confirms interruption, `is_error`
reports error, and otherwise the job is done. SDK exceptions surface
explicitly.

The sidebar uses `list_sessions()` across projects including CLI sessions.
`get_session_messages()` supplies text and thinking, not tool history;
timestamps come from the `.jsonl` matched by `uuid`. Because the transcript
is rooted in the cwd's project directory, `/cwd` is rejected after the
first turn. `get_server_info()` supplies models without a prompt and is
cached for ten minutes; `default` appears as Auto. Accept edits uses
`acceptEdits` and Auto uses `auto`: the CLI decides which calls pass, and
Bureau asks for a one-time decision on those it forwards, except recognized
read tools. When a model lacks Auto support the CLI falls back to `default`.
`GET /api/chats/<id>/usage-status` returns the chat's last context usage and
`GET /api/statistics/claude/limits` the account's last plan limits, shown in
Statistics; both are kept in memory only. `AskUserQuestion`,
including multiselect, uses persistent job interactions. Claude rewind
forks before the selected message, without modifying the original session.
With files, `rewind_files` runs first on a temporary resumed client; only
prompts from `chats.claude_files_from` onward have checkpoints, and a failure
leaves the conversation unchanged with an `uncertain` outcome. The SDK does
not list the files it restores. The new chat is initialized natively on its
first send. Claude reasoning passes `effort` even for Auto; Claude Code may
apply a lower effort based on model or settings.

Outside Ask and Plan, each job offers the in-process `bureau` MCP server.
`send_file` copies a regular file (up to 100 MB, inside the chat's
directories) to the profile's `shared-files` and exposes it only as an
authenticated download; deleting the chat deletes the copies. `notify` queues
a Web Push, at most ten per turn, and replaces the CLI's `PushNotification`,
which needs Remote Control.

The `claude_browser` setting, off by default, adds `--chrome` to turns outside
Ask and Plan: the CLI talks to the Claude in Chrome extension on Bureau's
host. Browser actions ask in Accept edits and may run unasked in Agent and
Auto.

With `claude_suggestions`, on by default, the CLI predicts the next message
about a second after the result, using one more request, and may offer none.
The Python SDK discards that message type, so `providers/claude/suggestions.py`
extends its internal transport: recheck it at every SDK update. The job ends
at once; the client stays open for up to eight seconds or until the next turn.
The text arrives through the `suggestion` SSE event and `usage-status`, and is
kept in memory only.

`@` in the composer searches the chat directory with `GET /api/project-files`:
files known to Git, except ignored ones, or a bounded walk outside
repositories. Claude Code expands the inserted `@path` by attaching the file;
other providers receive the path as text.

`total_cost_usd` is session-cumulative; `usage` is per-turn. Bureau
estimates turn cost from the difference between cumulative totals when
both are known and calculates cache share as
`cache_read / (input + cache_read + cache_creation)`. These details live
in page memory and transient job results, not persisted cost records.
Reopened sessions show the native model but not cost/cache; the SDK does
not expose historical totals after the turn closes. There are no monthly
Claude statistics. `GET /api/claude/settings` reports SDK versions and
status, Claude authentication method, `ANTHROPIC_API_KEY` usage, and the
active commit's hash and date.

### Copilot Studio provider

[`providers/studio/`](../providers/studio/) uses Direct Line from the
backend without the local Copilot CLI runtime. Bureau owns Studio chat
history. Studio can also generate titles and Git commit subjects through
temporary conversations separate from visible chats.

Direct Line secrets and tokens are encrypted with Fernet using a key in
the same profile. Saving and removal require HTTPS; the API does not
return the values. User IDs take the form `dl_<UUID>`. Errors contain the
operation and a stable code, not secrets or upstream messages. A 403 alone
does not establish the cause.

## Security boundaries

Login uses password hashes and cookies signed with a persistent key. Shell
and MCP tools run as the service user. Chat deletion checks jobs and CLI
locks. A provider's delegated permissions are not a common security
boundary. See [security and privacy](../SECURITY.md).

Temporary root access (`bureau/services/root_access.py`, Linux and macOS) relies on
the `sudo` credential cache, with no privileged component. The window is global:
agents share a UID and, for Copilot and Codex, a process, so a per-session limit
would not be real. It asks for the system password because an agent could flip a
plain switch. The password is verified with `sudo -k -v`, which ignores the cache:
with `sudo -v` alone, any password could extend an open window. A thread renews the
cache until the deadline and then clears it with `sudo -K`. State is only in memory:
if Bureau crashes, access ends with the `sudo` timeout. The same happens
if the computer sleeps past that timeout: on wake-up the renewal fails and the window
closes.

On Windows (`bureau/services/windows_root_access.py`) the UAC prompt is the
confirmation and starts an elevated `root_helper.py` in the user's session: there is no
permanent service. The helper only listens on the loopback; both ends prove with HMAC
that they know a random key stored in the profile, so any process of the same user can
use it. There is no way to extend a window: a new one needs a new prompt and replaces
the previous helper. The helper survives a Bureau restart, which finds it through
`root_helper.json`, and ends at sign-out. On revocation, started commands finish;
`stop.ps1` interrupts them, because it cannot terminate elevated processes.

## Service and updates

### Supervision

Restart and update check Bureau activity, queues, and unreconciled rewinds,
not external CLI sessions. Restart requires known supervision. For systemd,
`MainPID` must match and `Restart` must be `always` or `on-failure`. For
launchd, the `pid` in `launchctl print` must match and the LaunchAgent must
set `KeepAlive`, at least for unsuccessful exits. On
Windows the scheduled task runs `pythonw.exe` with `run-hidden.py`, which
starts `run-bureau.ps1` with `CREATE_NO_WINDOW` and waits for it. PowerShell
sets `BUREAU_SUPERVISOR_PID` and launches the app through the same
no-console launcher, which writes the service logs. Bureau checks that
the supervisor is alive and is an ancestor. Installers update the task
while the service is stopped. Relaunch is the supervisor script's
responsibility; Bureau cannot itself verify a future restart.

### GitHub Release updates

The updater does not follow a branch or upstream. It resolves the GitHub
repository from `origin`, verifies its identity via the API, and selects
the published stable release with the highest SemVer. Public API reads
are unauthenticated; private repository reads use `gh api` under the
service user's noninteractive identity. The remote tag is resolved to the
full commit SHA, including annotated tags. Confirmation binds repository,
branch or detached HEAD, starting revision, release ID, tag, version, and
SHA. Before updating, Bureau rechecks that exact release, tag, SHA, clean
worktree, and ancestry. A newer release does not change the selection;
moved tags, removed releases, divergent history, and failed checks block
the update. Cached verification errors are not an “up to date” result.

Branch updates fast-forward; detached HEAD stays detached. No downgrade,
reset, or stash. Manual scripts reuse selection and verification and
update base requirements and already installed SDKs. They require the
service stopped and port free and never start or stop it. For a live
instance use Settings, which applies the activity guards above. Manual Git
updates to intermediate commits are outside Bureau's updater. See the
[release update checks](TESTING.md#aggiornamenti-da-github-release).

### Installation and portability

`deploy/linux/`, `deploy/macos/`, and `deploy/windows/` have matching `install`, `start`,
`stop`, `status`, `update`, and `uninstall` scripts. A fresh install
checks out the latest stable release tag; an existing checkout uses its
revision. Linux uses apt for missing prerequisites and registers systemd.
Windows uses winget for Git/Python and registers an interactive scheduled
task to access user profiles and credentials. macOS registers a user
LaunchAgent without `sudo`, so Bureau runs in the desktop session with its
profiles and keychain. Its scripts support Bash 3.2 and avoid the
`/usr/bin/git` and `/usr/bin/python3` placeholders. `stop` runs `launchctl
bootout` but keeps the plist, so Bureau starts at the next sign-in; if
`bootout` reports an error, it sends SIGTERM and checks that launchd does not
restart the process. Each offline install rewrites the plist with the current
`PATH` and CLI paths. On Intel Macs, `constraints.txt` pins the last
`cryptography` version with wheels for them. All start Bureau and probe
HTTPS before reporting success. Provider detection checks binaries,
optional SDKs, and local Studio credentials; it does not call agents or
verify remote authentication. Login and Settings remain available without
providers.

The systemd unit captures the shell's `PATH` and explicit CLI paths
(`COPILOT_BIN`, `CLAUDE_BIN`, `CODEX_BIN`, `ANTIGRAVITY_BIN`), profile
paths (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`), and TLS paths. Change them with
`sudo systemctl edit bureau.service`, without putting secrets in the unit.
The macOS LaunchAgent captures the same variables but is rewritten at each
install: to change them, stop Bureau and rerun `install.sh` with all of them
set, because missing ones are removed.
On Windows use persistent user environment variables. `status` points to
the supervisor logs.

Before modifying a systemd unit, LaunchAgent, or task, scripts check that it belongs to
the checkout and user. `stop` stops the systemd service, the LaunchAgent, or the Windows
task and supervised process tree, then checks the configured HTTPS port
is no longer listening. Stopping the task alone is insufficient: Windows
records descendants before stopping it, and rechecks PID and creation
time before killing survivors. Linux and macOS uninstall removes supervision and
the virtual environment, preserving checkout and data. Windows uninstall
removes the checkout after confirmation and the Bureau data directory only
after a separate confirmation; native provider profiles are untouched.

The installer stores the HTTPS port as an ASCII decimal integer in
`bureau_tls_port` under the instance data directory. Bootstrap hands the
choice to the checkout; reinstall keeps the proposed default unless the
user changes it. Only a missing file implies `7891`; invalid values fail.
`Config.tls_port`, the local probe, and management scripts read this source,
not a setting in the unit, LaunchAgent, or task. On Windows, use `process_exists` with
`OpenProcess` instead of `os.kill(pid, 0)`, which terminates the process.
Instance locking uses `msvcrt.locking`; files and subprocesses use explicit
UTF-8 and runtime-written files use LF.

### HTTPS listener and certificates

Uvicorn is the sole server on Linux, macOS, and Windows: one process, one HTTPS
listener on the configured port, no fallback HTTP port, and no trusted
proxy headers. TLS or bind failure stops startup with nonzero status.
Uvicorn's access log is disabled in favor of `bureau.access`. Shutdown
closes job SSE streams before Uvicorn's graceful wait, which an open page
would otherwise hold for its full 10 seconds; unreachable clients still can.
`SessionMiddleware` uses `bureau_secret` and Secure, HttpOnly,
SameSite=Lax signed cookies. The service worker is network-only: it does
not cache APIs, credentials, or conversations.

Set both `BUREAU_TLS_CERT` and `BUREAU_TLS_KEY` to supply a certificate
and key; a lone path is an error. This skips
`ensure_tls_certificates`, validates the pair immediately with
`SSLContext.load_cert_chain`, and leaves `/api/tls/ca` at 503 because no
local CA is available to download. Otherwise Bureau generates and renews
a CA under `bureau_tls/`. SANs come from the hostname, FQDN, name
resolution, and `ip -j address show` (on macOS, `ifconfig` and the Bonjour
`<name>.local` name instead of `ip`), including private and RFC 6598
shared space addresses. Only the local CA certificate is downloadable
after login.

With a local CA, startup regenerates the server certificate when addresses
change. To force a renewal, stop Bureau, rename `server.crt`, and
[restart via the service scripts](guide/service.md).
Renaming the entire `bureau_tls/` directory instead creates a new CA on
restart. Protect backed-up keys and
[repeat trust setup on client devices](guide/connect.md).

## Web Push notifications

Push is opt-in per browser and origin. Subscriptions are in SQLite;
the VAPID key is generated on first use and stored under `bureau_push/`
with private permissions. Authenticated HTTPS APIs register, renew, and
delete subscriptions; mutations also check origin and an anti-CSRF header.
Only supported push endpoints are allowed and delivery does not follow
redirects.

Async jobs notify on terminal states for all providers and on pending
questions for Copilot and Claude. Encrypted delivery runs off the job
loop. Expired subscriptions remain inactive until removed or replaced,
and other delivery errors are logged without retry. Question TTL does
not exceed its deadline. Payloads contain folder, title, and a limited
event preview; the service worker shows a notification and opens the chat.
Subscription renewals not delivered to the server are synchronized on
reopen. Local notifications are separate and suppressed where push
is active.

## Non-goals

Native GitHub integration, review agents in the UI, and cross-provider
history conversion are out of scope.
