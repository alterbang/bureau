<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/bureau-header-en-light.png">
    <img src="docs/screenshots/bureau-header-en-dark.png" width="680" alt="Bureau — One place for all your agents.">
  </picture>
</h1>

<p align="center">
  <a href="docs/guide/install.md">Install</a> ·
  <a href="docs/guide/README.md">Guide</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="README-it.md">Leggi in italiano</a>
</p>

Bureau turns a computer that is always on, even a Raspberry Pi, into the home
of your coding agents. Your **GitHub Copilot, Claude and Codex** sessions live
there. Open them from the browser of any desktop or phone: they keep working
when you close it.

They are the same sessions you start in the terminal, with nothing to import.
Bureau adds no account, no relay and no telemetry of its own.
**Antigravity** and **Copilot Studio** work too.

<p align="center">
  <a href="docs/screenshots/desktop-en.png"><img src="docs/screenshots/desktop-en.png" width="840" alt="Bureau on desktop with the session list, chat and Git inspector"></a>
</p>
<p align="center"><em>Real interface, sample data.</em></p>

> [!WARNING]
> Bureau is for one person on a trusted network. Agents run with your user's
> permissions: do not expose it to the public Internet.
> Read the [security notes](SECURITY.md).

## What you can do

- **Leave it running.** Jobs and queued messages stay on the server. Lose the connection or close the browser: the work goes on, and your phone tells you when it ends.
- **Pick up any session.** Copilot, Claude and Codex chats started in the terminal appear in Bureau, grouped by project.
- **Decide from the phone.** In Claude's **Accept edits** and Codex's **Agent (request approval)** modes, the agent asks before going further: open the notification and choose **Allow** or **Deny**.
- **[Schedule prompts](docs/guide/automate.md)** every hour, day, weekday or week.
- **[Give a chat its own worktree](docs/guide/automate.md#work-in-a-separate-worktree)**, so two agents can work on one repository.
- **[Commit from the chat](docs/guide/git.md).** Bureau proposes the message; you revise or confirm it.
- **See what happened.** Branch, changed files, tools used and queued messages sit next to the conversation.
- **Search every chat** and open the exact message.
- **[Grant root for a limited time](docs/guide/service.md#temporary-root-access)** on Linux and Windows. A badge shows the time left and revokes it.
- **[Move a chat to another computer](docs/guide/sessions.md#forward-sessions-between-instances)** that runs Bureau.

<p align="center"><img src="docs/screenshots/mobile-en.png" width="240" alt="The same session on a phone"></p>

### Prompts on a schedule

Each run opens a new chat, ready to read when you are.

<p align="center">
  <a href="docs/screenshots/scheduled-en.png"><img src="docs/screenshots/scheduled-en.png" width="840" alt="Scheduled page with a daily dependency check, its latest runs and a paused weekly summary"></a>
</p>

### Settings you can search

Eight pages, each with its current state in the index.

<p align="center">
  <a href="docs/screenshots/settings-en.png"><img src="docs/screenshots/settings-en.png" width="840" alt="Settings with the index of pages on the left and the Agents page open"></a>
</p>

## Install

You need Git and Python 3.11 or later. Run the installer as your regular user:
it asks for a password, starts Bureau as a service and checks HTTPS.

**Linux** (systemd)

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/linux/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

**macOS** (Apple Silicon or Intel)

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/macos/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

**Windows** (PowerShell, no WSL needed)

```powershell
irm https://raw.githubusercontent.com/alterbang/bureau/main/deploy/windows/install.ps1 | iex
```

They install the latest stable release. To read the code first, see
[install from a clone](docs/guide/install.md).

Then [connect your browser and phone](docs/guide/connect.md) and
[set up a provider](docs/guide/providers.md). You can try the interactive guide
without one.

## Away from home

Do not publish Bureau on the Internet. Reach it through a private network such
as [Tailscale](https://tailscale.com): the certificate Bureau creates also
covers the computer's Tailscale address.
[How to connect](docs/guide/connect.md#away-from-home).

## What each provider supports

| | Copilot | Claude | Codex | Antigravity | Copilot Studio |
| --- | --- | --- | --- | --- | --- |
| Modes | Ask, Plan, Agent, Autopilot | Ask, Plan, Accept edits, Auto, Agent | Ask, Agent, Agent (request approval) | Agent | Agent |
| Sessions started in the terminal | ✓ | ✓ | ✓ | – | – |
| Steer or queue while it works | ✓ | ✓ | ✓ | – | – |
| Rewind and copy chats | ✓ | ✓ | ✓ | – | – |
| Forward chats | ✓ | ✓ | – | – | – |
| Git commands in the chat | ✓ | ✓ | ✓ | ✓ | – |
| Image generation | ✓ | – | ✓ | ✓ | – |

**Settings → Agents → Feature comparison** has the full list. Providers are
modules: [add your own](CONTRIBUTING.md), for example for Ollama or Mistral.

## Where your data goes

You host the interface, not the models. Prompts, code and tool output go to the
provider you choose, under your own account and its limits. Settings, jobs,
uploads and certificates stay on your computer. Bureau itself contacts GitHub to
check for releases, and your browser's push service if you turn on
notifications. [Details](docs/guide/privacy.md).

## Guide

| | |
| --- | --- |
| [Install](docs/guide/install.md) | Linux, macOS, Windows, options, ports |
| [Connect](docs/guide/connect.md) | Certificates, phone app, notifications |
| [Providers](docs/guide/providers.md) | Set up each agent |
| [First chat](docs/guide/first-chat.md) | Modes, permissions, `/badge` |
| [While it works](docs/guide/working.md) | Questions, steering, queue, inspector |
| [Schedules and worktrees](docs/guide/automate.md) | Unattended and parallel work |
| [Git](docs/guide/git.md) | Status, commits, branches, releases |
| [Images](docs/guide/images.md) | Generate and preview |
| [Copy, rewind, forward](docs/guide/sessions.md) | Move chats around |
| [Customize](docs/guide/customize.md) | Settings, themes, MCP servers, skills, usage |
| [Run the service](docs/guide/service.md) | Restart, update, root access, back up, uninstall |
| [Privacy](docs/guide/privacy.md) | What runs locally |

To work on Bureau, read [CONTRIBUTING](CONTRIBUTING.md) and the
[architecture](docs/ARCHITECTURE-en.md).

---

Bureau is an independent open-source project. It is not affiliated with,
endorsed by, or sponsored by any of the providers mentioned here. All
trademarks, logos, and product names belong to their respective owners.
References to them identify products and describe compatibility.

Copyright © 2026 Paolo Franchini · [AGPL-3.0-only](LICENSE)
