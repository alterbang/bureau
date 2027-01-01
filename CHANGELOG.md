# Changelog

All notable user-facing changes to Bureau are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Temporary root access on macOS**, with the system password as on Linux. macOS normally needs the
  one-time `sudo` setting described in the service guide.

## [0.9.0] - 2027-01-01

**Bureau on the Mac, and Codex on a par.** Bureau now installs on macOS. Codex
chats can be steered, queued, copied and rewound, and agents can get
administrator access for a limited time. Includes the changes released in 0.8.8
and 0.8.9.

### Added

- **Temporary root access.** Turn it on in **Settings → Agents** or with `/root 15m`, `/root 2h` or
  `/root 3d`, and agents can run commands as root until the time runs out. A badge in the header
  shows the time left and revokes it. Linux asks for the system password; Windows asks for
  confirmation on the PC and can keep access until you sign out.
- **macOS installer.** Bureau installs on Apple Silicon and Intel Macs as a LaunchAgent that starts
  at sign-in, with the same service commands and the same restart and updates from Settings.
- **Codex:** a mode that asks for approval, steering and message queue, copy, rewind into a new chat,
  reasoning levels, and context and token use.
- **Copilot:** slash commands in the composer, including `/compact`, `/context`, `/review` and
  `/research`.
- Images with Windows drive paths are shown in answers.

### Changed

- Folder, branch and usage move to a line below the composer, hidden on phones while the
  keyboard is open. A circle fills up with the context use of Claude, Codex and Copilot, and
  turns orange from 80%.
- Separate worktrees start from `/worktree` or from the branch name below the composer, no longer
  from a button in every new chat.
- The folder name below the composer opens the project picker. If the chat cannot change folder,
  the picker, also from `/cwd`, opens a new chat in the chosen one.
- On phones the composer has narrower margins and sits closer to the keyboard.
- Claude's plan limits move from the chat to **Settings → Usage**.
- Settings open on an index with eight pages, each with its current state, and a search that goes
  straight to a setting. Statistics become the Usage page.

### Fixed

- Copilot's local statistics list the month's sessions again.
- Chats from the other providers stay in the list when the Copilot CLI is not installed.
- `/git branch switch`, `/git branch delete` and `/git pull` work when Copilot has never been used,
  and a problem reading its sessions no longer blocks chats of other providers.
- Bureau installs again with the Claude SDK on Python 3.11.
- Opening an old Claude chat no longer moves it to the top of the list as if it were recent.
- Opening an existing chat no longer moves the focus to the composer.
- On Windows, a browser opened from a chat no longer blocks restarts, and scheduled tasks with quoted
  paths no longer stop Bureau from finding its own.

## [0.8.7] - 2026-12-27

**Prompts on a schedule, chats in their own worktree.** Bureau can now run a
prompt every hour, day, weekday or week, and start a chat on a separate copy of
the repository. Search covers every chat, and Claude shows its background tasks.

### Added

- **Scheduled page.** Each run opens a new chat. A missed run is caught up once within a week; overlapping runs are skipped and recorded.
- **Separate worktrees.** A new chat can work on its own `bureau/…` branch. The worktree is removed with its last chat, unless that would discard work.
- **Search across chats.** Find words in titles and messages, and open the exact message.
- **`@` in the composer** to mention project files.
- **`/badge`** to tell an agent that it is running in Bureau.
- New chats from a folder in the sidebar.
- Claude: message queue, background tasks and subagent activity, with a stop button for each task.
- Claude: files to download and push notifications sent from the chat.
- Claude: use of the browser on the host computer, off by default.
- Claude: a suggested next message after each turn, which you can turn off.

### Changed

- Claude's **Approve** mode is replaced by **Accept edits** and **Auto**.
- Claude's context use and plan limits appear above the composer.
- Clearer slash command suggestions, agent setup and version checks.

### Fixed

- Claude background tasks could drop prompts or stop subagents.
- The Codex CLI bundled with the Windows desktop app is found when it is not on `PATH`.
- Connection warnings appear only while a job is pending.
- Unread replies are tracked correctly, and Claude command output is shown.

## [0.8.6] - 2026-12-25

**Images in answers, and chats that survive a moved folder.** You can attach an
image when an agent asks you a question, and preview pictures stored on the
computer running Bureau.

### Added

- Image attachments in answers to an agent's questions.
- Previews for local images linked in a chat, for signed-in users only.
- Recovery of interrupted requests, Claude session paths and chats whose folder has moved.

### Changed

- Claude models are listed by their display names.
- Compact sidebar buttons, single-color provider icons and tidier chat details.

### Fixed

- TLS connection errors on Windows.
- Windows paths in MCP server commands.

## [0.8.5] - 2026-12-23

**Fewer pop-ups.** Git choices and confirmations moved into the chat, and the
browser's own dialogs are gone.

### Added

- Folder and option pickers when installing Bureau or copying a chat.
- Buttons for message actions that work with a keyboard and a screen reader.
- The instruction files used by a Copilot session, listed in the inspector.
- A favicon.

### Changed

- Bureau's own dialogs replace the browser's.
- `/git commit` asks what to include, and for your confirmation, in the chat.

## [0.8.4] - 2026-12-21

**Steer Claude, review every commit.** Claude accepts corrections while it
works, and `/git` proposes commit messages and release notes that you can revise
before confirming.

### Added

- Claude: steering during a turn, file rewind and PDF attachments.
- Copilot: Plan mode.
- A review step for `/git commit` and `/git release`, in your language.
- Copy a received message, or quote it in your reply.

### Changed

- A simpler provider comparison, sorted by number of features.

### Fixed

- Interrupting Claude, and recovering jobs after a cancellation.

## [0.8.3] - 2026-12-20

**Releases from the chat.** `/git release` writes the notes from your commits.

### Added

- A button to copy code blocks.
- Release notes generated from Git commits.
- Explicit version numbers, as in `/git release 1.2.0`.

### Changed

- Generated commit messages are checked before they are used.

## [0.8.2] - 2026-12-19

**New provider icons,** served by your own instance to signed-in users.

## [0.8.1] - 2026-12-19

**A friendlier Windows installer.**

### Added

- Interactive setup on Windows, with a choice of HTTPS port and folder.

### Changed

- Agent is the default mode, and each chat remembers its own.
- Uninstalling on Windows asks for confirmation before removing anything.

### Fixed

- Stricter checks on the HTTPS port in the Windows installer.

## [0.8.0] - 2026-12-18

**The Bureau opens.** Initial public release.

### Added

- Self-hosted web interface for one user on a trusted LAN, with HTTPS on a configurable port (default `7891`).
- GitHub Copilot, Claude, Codex, Antigravity and Copilot Studio in one interface, with a feature comparison in Settings.
- Native session history for Copilot, Claude and Codex. Copy or forward Copilot and Claude chats between projects or Bureau instances without moving project files.
- Background jobs that continue while the browser is closed and the service is running, with Web Push notifications.
- Session inspector with Git changes, tool activity and queued messages.
- Guides, interface and interactive tour in English and Italian.
- Linux systemd service and Windows scheduled task.
- Updates from stable GitHub Releases, confirmed in Settings or run from the terminal.

[0.9.0]: https://github.com/alterbang/bureau/releases/tag/v0.9.0
[0.8.7]: https://github.com/alterbang/bureau/releases/tag/v0.8.7
[0.8.6]: https://github.com/alterbang/bureau/releases/tag/v0.8.6
[0.8.5]: https://github.com/alterbang/bureau/releases/tag/v0.8.5
[0.8.4]: https://github.com/alterbang/bureau/releases/tag/v0.8.4
[0.8.3]: https://github.com/alterbang/bureau/releases/tag/v0.8.3
[0.8.2]: https://github.com/alterbang/bureau/releases/tag/v0.8.2
[0.8.1]: https://github.com/alterbang/bureau/releases/tag/v0.8.1
[0.8.0]: https://github.com/alterbang/bureau/releases/tag/v0.8.0
