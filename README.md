<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/bureau-header-en-light.png">
    <img src="docs/screenshots/bureau-header-en-dark.png" width="680" alt="Bureau — One place for all your agents.">
  </picture>
</h1>

<p align="center"><a href="README-it.md">Leggi in italiano</a></p>

Bureau is a **self-hosted web interface for coding agents**. Run it on the
Linux or Windows computer where you keep your projects. Connect from your
desktop or phone over HTTPS. It’s built for **one person on a trusted LAN**.

> [!WARNING]
> Do not expose Bureau to the public Internet.

Start a GitHub Copilot session in the terminal, reopen it from your phone
and ask it to run the tests. Switch to a separate Claude or Codex chat
while you wait. Closing the browser doesn’t stop the job, but stopping
the Bureau service does.

**Providers are fully modular.** Missing your favorite?
You can [contribute to Bureau](CONTRIBUTING.md) by building a new provider
for **Ollama**, **Mistral**, or **DeepSeek**, for example.

## Contents

- **Explore:** [Screenshots and demos](#screenshots-and-demos), [what runs locally](#what-runs-locally), and [mobile app and notifications](#mobile-app-and-notifications)

- **Get started:** [Installation](#installation), [provider setup](#set-up-your-providers), and [browser access](#connect-from-your-browser)

- **Work with sessions:** [Your first chat](#your-first-chat) and [forward sessions between instances](#forward-sessions-between-instances)

- **Maintain Bureau:** [Service commands](#manage-the-service) and [data and backups](#data-and-backups)

- **Project documentation:** [Architecture](docs/ARCHITECTURE-en.md), [contributing](CONTRIBUTING.md), [security and privacy](SECURITY.md), and [changelog](CHANGELOG.md)

---

## Screenshots and demos

The same session on desktop and mobile, shown with sample data. Select either
screenshot to see it at full size.

<p align="center">
  <a href="docs/screenshots/desktop-en.png"><img src="docs/screenshots/desktop-en.png" width="840" alt="Bureau on desktop with the session list, chat and Git inspector"></a>
</p>
<p align="center"><em>Desktop — Session list, chat, and Git inspector</em></p>

<br>

<p align="center">
  <a href="docs/screenshots/mobile-en.png"><img src="docs/screenshots/mobile-en.png" width="320" alt="The same trail search conversation on a phone"></a>
</p>
<p align="center"><em>Mobile — The same conversation on a phone</em></p>

### Bureau in action

**Desktop** — Switch to Claude while GitHub Copilot keeps working.

<p align="center">
  <img src="docs/screenshots/switch-en.gif" width="840" alt="Ask Copilot to add an export button, choose both GPX and GeoJSON when prompted, then open the Claude session below it. Copilot’s green indicator stays on.">
</p>

<details>
  <summary><strong>Desktop</strong> — Inspect Git changes and tools used</summary>
  <br>
  <p align="center">
    <img src="docs/screenshots/inspector-en.gif" width="840" alt="Animated demo: open the session inspector to see the current branch, modified files and tools the agent used.">
  </p>
</details>

<details>
  <summary><strong>Mobile</strong> — Continue the conversation from your phone</summary>
  <br>
  <p align="center">
    <img src="docs/screenshots/reply-en.gif" width="320" alt="Animated demo: ask the agent to add search tests and review the results on your phone.">
  </p>
</details>

## What runs locally?

**Your browser connects directly to Bureau.** You don’t need to enable [Copilot CLI Remote](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/steer-remotely), [Claude Code Remote Control](https://code.claude.com/docs/en/remote-control), or [Codex remote access in the ChatGPT app](https://learn.chatgpt.com/docs/remote-connections).

**You host the interface, not the models.** Bureau uses your existing
provider accounts and tools. Provider charges and usage limits still apply.
Agents can run commands and edit files with the permissions of the user
running Bureau. [Read the security and privacy notes](SECURITY.md).

Bureau doesn’t sync your chat history to the cloud. Your provider still
processes your requests under its own privacy policies, and its own sync
settings still apply. For example, [Copilot CLI session syncing](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/session-data#session-syncing)
is separate from remote control.

### On your phone or a second computer

Install Bureau on your phone as a **progressive web app (PWA)**, straight
from your browser. [Web Push notifications](#mobile-app-and-notifications)
let you know when a task ends or Copilot or Claude needs your input,
**even when the app is closed**.

**[Take a session to another Bureau](#forward-sessions-between-instances).**
Forward a Copilot or Claude session directly to another instance on your
private network and pick up the conversation there, without exporting it
by hand.

---

## Installation

Bureau runs directly on the host as a **supervised service**. There is no
official Docker image or Compose file.

Run the [Linux](#linux) or
[Windows](#windows) installer as your regular user. It checks for Git and
Python 3.11+, asks you to set a password, starts Bureau and verifies HTTPS.

> [!TIP]
> **Just exploring?** You can [connect and try the guide](#connect-from-your-browser)
> without a provider. To chat right away, [set up your provider](#set-up-your-providers)
> first so the installer can detect its CLI.

The shortcuts below run a script from `main` that installs the latest stable
GitHub Release on a fresh machine. To review the code before running it,
clone the repository, check out the [release tag](https://github.com/alterbang/bureau/releases/latest)
you want, inspect the [Linux](deploy/linux/install.sh) or [Windows](deploy/windows/install.ps1)
installer in that checkout and run the [install command](#manage-the-service)
there. A clone uses its checked-out revision.

### Linux

You need `curl`, systemd and access to `sudo`. Run the script **without**
`sudo`. It registers `bureau.service` to start at boot. If `apt-get` is
unavailable, install Git, Python 3.11+ with `venv` and `iproute2` first.

Choose the HTTPS port (Enter keeps the saved port, or uses `7891` on a fresh
install) and the installation folder: the default `~/.local/share/bureau`,
a `bureau` subfolder of the current directory, or a custom path.
Reconfiguring an existing checkout uses that checkout.

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/linux/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

### Windows

Run this line in PowerShell. The installer uses `winget` if Git or
Python is missing. The **Bureau** scheduled task starts at sign-in and
runs while you’re signed in to Windows.

Choose the HTTPS port (Enter keeps
the saved port, or uses `7891` on a fresh install) and the installation folder:
the default `%LOCALAPPDATA%\Programs\Bureau`, a `bureau` subfolder of the
current directory, or a custom path. Reconfiguring an existing checkout uses
that checkout.

```powershell
irm https://raw.githubusercontent.com/alterbang/bureau/main/deploy/windows/install.ps1 | iex
```

### Installer options

The installer automatically includes the SDK for each detected GitHub Copilot
or Claude CLI in Bureau’s Python environment (`.venv`). Detection uses the
installer’s `PATH` and any `COPILOT_BIN` or `CLAUDE_BIN` override; it does
not verify authentication.

You can also explicitly include SDKs for CLIs not yet installed. Other
providers don’t need an SDK. `none` skips automatic selection; it does not
uninstall SDKs already present.

| Option | Linux | Windows |
| --- | --- | --- |
| GitHub Copilot SDK | `--providers copilot` | `-Providers copilot` |
| Claude Agent SDK | `--providers claude` | `-Providers claude` |
| Both SDKs | `--providers all` | `-Providers all` |
| Disable automatic SDK selection | `--providers none` | `-Providers none` |
| HTTPS port (default `7891`) | Interactive prompt or `--port 8443` | Interactive prompt |

**Linux:** append options after `./bureau-install.sh` in the one-liner.

**Windows:** download the script and run it with `-File`. For example, to install
both SDKs (the port is requested interactively):

```powershell
$installer = Join-Path $env:TEMP 'bureau-install.ps1'
iwr -UseBasicParsing https://raw.githubusercontent.com/alterbang/bureau/main/deploy/windows/install.ps1 -OutFile $installer
if ($?) { powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Providers all }
```

## Set up your providers

Set up at least one provider as the user who runs Bureau. GitHub Copilot
is optional. If you installed the Copilot or Claude CLI **after** Bureau
and its SDK is missing, [stop Bureau and rerun the installer](#manage-the-service)
so it can detect the CLI and add the SDK.

| Provider | Setup on the computer running Bureau |
| --- | --- |
| GitHub Copilot | Install [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/overview) and sign in. |
| Claude | Install [Claude Code](https://code.claude.com/docs/en/setup) and sign in with `claude auth login`. If set for the service, `ANTHROPIC_API_KEY` takes precedence. |
| Codex | Install [Codex CLI](https://developers.openai.com/codex/cli/) with `app-server` support and run `codex login`. |
| Antigravity | Install the [Antigravity CLI](https://antigravity.google/docs/getting-started?tab=cli) and run `agy acp --login`. Agent mode automatically approves commands and file edits. |
| Copilot Studio | Save a Direct Line secret in **Settings → General**. Bureau uses the European endpoint. |

**To add a provider**, create a module in `providers/` and declare its
capabilities in the [provider registry](providers/registry.py).
Bureau uses those capabilities to show the controls each provider supports.

## Connect from your browser

By default, Bureau creates a local certificate authority (CA). Verify it
before installing it on a device: the device will trust every certificate
that CA signs.

1. Copy only the CA certificate over a trusted channel. Its path is
   `~/.bureau/bureau_tls/ca.crt` on Linux or `%LOCALAPPDATA%\Bureau\bureau_tls\ca.crt` on Windows.

2. Compare its SHA-256 fingerprint with the one the installer printed,
   then install it as a trusted CA. On iOS, also enable full trust under
   **Settings → General → About → Certificate Trust Settings**.

3. Open the HTTPS address printed by the installer or `status`. On another
   device, replace `localhost` with the computer’s LAN name or private IP,
   keeping the displayed port. Sign in with the password you set during installation.

If you have a trusted certificate, skip the local CA steps. Before installing
Bureau, set `BUREAU_TLS_CERT` and `BUREAU_TLS_KEY` in the service environment
to the absolute paths of the certificate chain and private key.

## Mobile app and notifications

Open Bureau’s HTTPS address on your device, then install it from the browser:

- **Android:** open the Chrome menu and choose **Install app**.

- **iPhone or iPad:** in Safari, choose **Share → Add to Home Screen**.
  Enable **Open as Web App** if shown, then tap **Add**. Web Push requires
  iOS or iPadOS 16.4 or later and the Home Screen app.

Launch Bureau from the Home Screen and sign in. Under **Settings → General →
Notifications**, select **Enable push notifications**, allow notifications,
then select **Send test push**. Repeat on each device.

Tap a task notification to open its chat. Your device must be able to reach
Bureau on your private network. Message previews may appear on the lock screen.

---

## Your first chat

The interactive guide opens on your first sign-in in each browser profile.
Press Esc to leave it, or replay it from
**Settings → Guide → Start the interactive guide**. It sends no prompts.
Switch between English and Italian in **Settings → General → Instance language**.

1. Check that your provider is enabled in **Settings → Providers**.
   Restart the service if prompted. **Feature comparison** shows which
   modes and tools each provider supports, including disabled providers.

2. In the left sidebar, choose a provider, model and mode. Switching
   providers starts a separate chat. Use **New chat** to start another
   conversation with the same provider.

3. Type `/` for available commands and `@` to mention a project file. If `/cwd` is available, use it to choose
   your project folder. Then try asking: *How do I run this project’s tests?*

Open the **Session inspector** on the right to see Git status, tools used
and queued messages. Select a section heading to expand or collapse it.
Your browser remembers each section's state. Find a conversation again under
**Folders** or **History**. **Search**, below Settings, finds words in the titles and messages of all chats and opens the exact message.

For GitHub Copilot, **Session instructions** lists the files reported by the
SDK at the end of the last completed turn in Bureau, in the SDK's merge order.
The list shows paths, not file contents.

Long-press a received message, or open its context menu, to copy its
original text or insert it as a Markdown quote in the composer.

Avoid using the same session in Bureau and the CLI at once.
**Delete** removes the native history, not just the sidebar entry.

Copilot’s **Fusion (Auto)** and **Fusion High (Auto)** are experimental.
High can use more credits. Agent permissions vary by provider and are not
a sandbox. Work only in trusted folders and review changes.
Claude’s **Accept edits** mode writes files in the project folder without
asking, and asks before shell commands, MCP tools and files elsewhere. In
**Auto**, Claude checks each action itself; models without Auto support ask
before writes and commands instead. Each approval applies to one invocation.

For Claude, the bar above the composer shows context use and plan limits after
each turn. Select either value for details. Limits require a Claude subscription.

### Tell the agent about Bureau

Agents do not know they are running in Bureau. Type `/badge`,
or its synonym `/bureau`, or select **Start session in the Bureau** in an empty chat
(hidden when the chat works in Bureau's own folder),
to send a short introduction that points the agent to
[docs/awareness.md](docs/awareness.md). The agent replies and waits for your
instructions; this uses one turn. If it opens the chat, your next message
becomes the title where renaming is supported. Once per chat is enough. Bureau shows an
illustrated badge; the full text stays in the native history. In Ask mode, some agents cannot read the file.
Not available for Copilot Studio.

In Claude chats, ask for a file from the project folder to get a download link
in the chat (up to 100 MB), or ask for a push notification at a point of your
choice. Deleting the chat also deletes the files it sent. Ask and Plan do not
offer these tools.

To let Claude use Chrome or Edge on the computer running Bureau, install the
[Claude in Chrome extension](https://claude.ai/chrome) there, sign in with the
same Claude account, then turn on **Settings → Providers → Claude in the
browser**. It is off by default: in Agent and Auto, Claude can act on sites
where you are signed in without asking.

After a Claude turn, a suggested next message may appear above the composer: tap
it, or press Tab in the empty composer, then edit or send it. Turn it off in
**Settings → Providers → Claude suggestions**.

### Generate images

In Agent mode, use `/image [low|medium|high] [description]` to request an
image rather than a text answer. Try `/image a trail map in watercolor`.
Without a description, `/image` uses the chat context when available.

GitHub Copilot (also Autopilot), Codex and Antigravity can use their native
image tools when allowed by your account and model. For example, `/image high a cat`
sets native quality on Copilot. On Codex and Antigravity, the optional level
guides visual detail in the prompt without controlling native quality or cost.
Generation may cost extra credits.

Open the preview or select **Download image** to save the
original. The image card shows available details such as the prompt, model,
dimensions, quality and credits. Image attachments are a separate capability.

Images linked as `file:///` in chat can be previewed from the machine running
Bureau (PNG, JPEG, GIF, WebP or AVIF; up to 32 MiB). They remain local and
must still exist at their original path. Authenticated users can access local
images readable by the Bureau service.

### Schedule recurring prompts

Open **Scheduled tasks** in the sidebar to run a prompt every hour, every day, on
weekdays or every week. Each run opens a new chat with the provider, model, mode
and folder you chose. Times follow the clock of the computer running Bureau, which
must be on with the service running; a missed time runs once at the next start,
within seven days. Modes that ask for approval wait for your answer, so pick one
that can finish unattended and only for folders you trust. Runs use your
provider's limits or credits.

### Work in a separate worktree

In a new chat inside a Git repository, select **Use a separate worktree** before
the first message to work on a separate copy with its own `bureau/…` branch.
It starts from the last commit: uncommitted changes and ignored files, such as
`.env` or `node_modules`, are not copied. The chat stays under the original
project folder. Deleting the chat removes the worktree, unless it has uncommitted
changes, and keeps the branch if it has commits not merged elsewhere.

### Copy or rewind a chat

For Copilot and Claude, **Copy** creates an independent chat in an existing
folder without copying files or switching Git branches. Claude **Rewind** also
creates a new chat before the selected message; it does not restore files.
Claude **Plan** waits for approval before implementation, and its questions
can be answered in the chat.

## Forward sessions between instances

Use **Forward** to send a Copilot or Claude chat to another Bureau instance,
for example from a desktop to a laptop. The recipient gets a new chat for the
same provider and the original stays on the sender. Only the history is
transferred, not project files, attachments, chat settings or running jobs.

> [!WARNING]
> **Use only on a trusted private network.** Bureau does not verify the
> recipient’s certificate. An impostor could intercept the token and history.

1. Under **Settings → General → Transfer chats between Bureau instances**,
   generate a token and save it on both instances.

2. Select **Test** in Settings, then **Forward** in the chat menu. Each time,
   enter the recipient’s hostname or IP and, separately, its HTTPS port if
   different from `7891`.

3. Check the recipient’s chat list before retrying an unconfirmed transfer.

---

## Manage the service

Run these commands from the installation directory as the user who installed
Bureau. The default directory is `~/.local/share/bureau` on Linux or
`%LOCALAPPDATA%\Programs\Bureau` on Windows.

| Action | Linux | Windows (PowerShell) |
| --- | --- | --- |
| Show status, URL and log location | `bash deploy/linux/status.sh` | `.\deploy\windows\status.ps1` |
| Stop | `bash deploy/linux/stop.sh` | `.\deploy\windows\stop.ps1` |
| Start | `bash deploy/linux/start.sh` | `.\deploy\windows\start.ps1` |
| Install or reconfigure | `bash deploy/linux/install.sh` | `.\deploy\windows\install.ps1` |
| Update while stopped | `bash deploy/linux/update.sh` | `.\deploy\windows\update.ps1` |
| Uninstall | `bash deploy/linux/uninstall.sh` | `.\deploy\windows\uninstall.ps1` |

**Restart or update.** Wait for active and queued work to finish and resolve
pending rewinds. In **Settings → General**, choose **Restart service** or
review the notes under **Bureau updates** and select **Update and restart**.
Bureau installs only the stable release you confirm. Update provider CLIs
separately. If an update fails, check the logs before restarting. There is
no automatic rollback.

**From the terminal.** Stopping Bureau interrupts active jobs. To update,
run `stop`, then `update`, then `start` only if the update succeeds.

To add an SDK or change ports, run `stop` followed by `install` with the desired
options. Automatic SDK detection also runs when installing while stopped.
The installer starts Bureau and keeps the saved port if you omit it. On Windows,
rerun it while stopped to update an existing scheduled task to the hidden launcher.

### Data and backups

Bureau stores settings, job data, uploads, credentials and TLS material in
`~/.bureau` on Linux or `%LOCALAPPDATA%\Bureau` on Windows.

> [!NOTE]
> **That directory alone is not a complete backup.** Copilot, Claude and Codex
> keep native session history in their own profiles. Back up those profiles
> and your projects separately. Protect backups as carefully as the machine itself.

### Uninstalling and reinstalling

**Linux** — Uninstalling removes the service and Python environment after
confirmation, preserving the clone and Bureau data.

**Windows** — Uninstalling requires confirmation and permanently removes
the entire installation directory,
including personal files and Git changes. A separate confirmation deletes
`%LOCALAPPDATA%\Bureau`; otherwise it is preserved. Provider profiles and native
sessions are not removed. Uninstall refuses paths containing filesystem links;
resolve those manually before retrying.

To reinstall, use the online command above
or a copy of the installer saved outside the removed directory: both ask
for the port and installation directory. If data was preserved, Enter keeps
the saved port.

If you no longer use the local CA, remove it from each device’s trust store.

---

Bureau is an independent open-source project. It is not affiliated with,
endorsed by, or sponsored by any of the providers mentioned here. All
trademarks, logos, and product names belong to their respective owners.
References to them identify products and describe compatibility.

Copyright © 2026 Paolo Franchini · [AGPL-3.0-only](LICENSE)
