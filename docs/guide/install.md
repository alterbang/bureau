# Install Bureau

Bureau runs directly on the host as a **supervised service**.

Run the [Linux](#linux), [macOS](#macos) or
[Windows](#windows) installer as your regular user. It checks for Git and
Python 3.11+, asks you to set a password, starts Bureau and verifies HTTPS.

> [!TIP]
> **Just exploring?** You can [connect and try the guide](connect.md)
> without a provider. To chat right away, [set up your provider](providers.md)
> first so the installer can detect its CLI.

The shortcuts below run a script from `main` that installs the latest stable
GitHub Release on a fresh machine. To review the code before running it,
clone the repository, check out the [release tag](https://github.com/alterbang/bureau/releases/latest)
you want, inspect the [Linux](../../deploy/linux/install.sh), [macOS](../../deploy/macos/install.sh) or [Windows](../../deploy/windows/install.ps1)
installer in that checkout and run the [install command](service.md)
there. A clone uses its checked-out revision.

## Linux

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

## macOS

Run the script **without** `sudo`, from a Terminal in your desktop session. If Git is
missing, macOS offers to install the Command Line Tools: complete that and run
the script again. If Python 3.11+ is missing, the installer uses Homebrew when
available; otherwise get it from [python.org](https://www.python.org/downloads/macos/).

Bureau runs as a LaunchAgent: it starts when you sign in and runs until you
sign out. macOS may report a new background item. While the Mac sleeps,
Bureau and its jobs are paused.

The port and folder choices are the same as on Linux.

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/macos/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

## Windows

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

## Installer options

The installer automatically includes the SDK for each detected GitHub Copilot
or Claude CLI in Bureau’s Python environment (`.venv`). Detection uses the
installer’s `PATH` and any `COPILOT_BIN` or `CLAUDE_BIN` override; it does
not verify authentication.

You can also explicitly include SDKs for CLIs not yet installed. Other
providers don’t need an SDK. `none` skips automatic selection; it does not
uninstall SDKs already present.

| Option | Linux | macOS | Windows |
| --- | --- | --- | --- |
| GitHub Copilot SDK | `--providers copilot` | `--providers copilot` | `-Providers copilot` |
| Claude Agent SDK | `--providers claude` | `--providers claude` | `-Providers claude` |
| Both SDKs | `--providers all` | `--providers all` | `-Providers all` |
| Disable automatic SDK selection | `--providers none` | `--providers none` | `-Providers none` |
| HTTPS port (default `7891`) | Interactive prompt or `--port 8443` | Interactive prompt or `--port 8443` | Interactive prompt |

**Linux and macOS:** append options after `./bureau-install.sh` in the one-liner.

**Windows:** download the script and run it with `-File`. For example, to install
both SDKs (the port is requested interactively):

```powershell
$installer = Join-Path $env:TEMP 'bureau-install.ps1'
iwr -UseBasicParsing https://raw.githubusercontent.com/alterbang/bureau/main/deploy/windows/install.ps1 -OutFile $installer
if ($?) { powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Providers all }
```
