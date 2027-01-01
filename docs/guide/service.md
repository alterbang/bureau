# Run the service

Run these commands from the installation directory as the user who installed
Bureau. The default directory is `~/.local/share/bureau` on Linux and macOS or
`%LOCALAPPDATA%\Programs\Bureau` on Windows.

| Action | Linux | macOS | Windows (PowerShell) |
| --- | --- | --- | --- |
| Show status, URL and log location | `bash deploy/linux/status.sh` | `bash deploy/macos/status.sh` | `.\deploy\windows\status.ps1` |
| Stop | `bash deploy/linux/stop.sh` | `bash deploy/macos/stop.sh` | `.\deploy\windows\stop.ps1` |
| Start | `bash deploy/linux/start.sh` | `bash deploy/macos/start.sh` | `.\deploy\windows\start.ps1` |
| Install or reconfigure | `bash deploy/linux/install.sh` | `bash deploy/macos/install.sh` | `.\deploy\windows\install.ps1` |
| Update while stopped | `bash deploy/linux/update.sh` | `bash deploy/macos/update.sh` | `.\deploy\windows\update.ps1` |
| Uninstall | `bash deploy/linux/uninstall.sh` | `bash deploy/macos/uninstall.sh` | `.\deploy\windows\uninstall.ps1` |

**Restart or update.** Wait for active and queued work to finish and resolve
pending rewinds. In **Settings → Service**, choose **Restart service** or
review the notes under **Bureau updates** and select **Update and restart**.
Bureau installs only the stable release you confirm. Update provider CLIs
separately. If an update fails, check the logs before restarting. There is
no automatic rollback.

**From the terminal.** Stopping Bureau interrupts active jobs. To update,
run `stop`, then `update`, then `start` only if the update succeeds.

To add an SDK or change ports, run `stop` followed by `install` with the desired
options. Automatic SDK detection also runs when installing while stopped.
The installer starts Bureau and keeps the saved port if you omit it. On macOS,
rerun it while stopped after changing `PATH` or the location of a CLI. On Windows,
rerun it while stopped to update an existing scheduled task to the hidden launcher.

## Temporary root access

Available on Linux, macOS and Windows.

### Linux and macOS

To let agents use `sudo` only when needed, choose **Enable** in
**Settings → Agents → Temporary root access**, or type `/root 15m`, `/root 2h`
or `/root 3d` in a chat. Enter the system password in the dialog, never in the
message. The limit is 30 days.

While access is active, agents in **every** chat can use `sudo`, and the header
shows the time left: select it to revoke, or type `/root off`. Restarting Bureau
also revokes it. Processes already started as root keep running. Codex modes with
a sandbox cannot use `sudo` even then.

Access has a purpose only if `sudo` normally asks for a password. If Settings
warns about `NOPASSWD`, find the rule with `sudo grep -r NOPASSWD /etc/sudoers /etc/sudoers.d`.
Before removing it with `visudo`, run `sudo -k; sudo -v` to check that you know the
password, and keep a root shell open until you have tried again.

<p align="center">
  <img src="../screenshots/root-en.png" width="480" alt="Temporary root access dialog with a duration of 2 hours and the system password field">
</p>

`sudo` must share its authorization between processes. Raspberry Pi OS already does,
macOS normally does not. If Bureau asks for it, run this as the Bureau user:

```bash
echo "Defaults:$(id -un) timestamp_type=global" | sudo tee /etc/sudoers.d/bureau-timestamp
sudo chmod 440 /etc/sudoers.d/bureau-timestamp && sudo visudo -c
```

With this setting, using `sudo` in your own terminal also authorizes agents until
`sudo` expires, usually 5 to 15 minutes. Run `sudo -K` to end it early.

If the computer sleeps until `sudo` expires, access ends before the time you chose.

### Windows

Use the same setting or `/root`, then confirm the User Account Control (UAC) prompt on
the PC's desktop, in person or through remote desktop. If it does not appear in front,
check the taskbar. Without a duration, access lasts until you sign out of Windows;
`/root 15m`, `/root 2h` or `/root 3d` set a limit.

Agents run administrator commands with `bureau-root <program> [arguments]`. The command
cannot ask for input. Agents in **every** chat can use it until you revoke access.
Restarting Bureau from Settings does not revoke it; `stop.ps1` does, and interrupts
administrator commands still running. If UAC is set to never notify, Bureau refuses
to enable access.

## Data and backups

Bureau stores settings, job data, uploads, credentials and TLS material in
`~/.bureau` on Linux and macOS or `%LOCALAPPDATA%\Bureau` on Windows.

> [!NOTE]
> **That directory alone is not a complete backup.** Copilot, Claude and Codex
> keep native session history in their own profiles. Back up those profiles
> and your projects separately. Protect backups as carefully as the machine itself.

## Uninstalling and reinstalling

**Linux and macOS** — Uninstalling removes the service and Python environment after
confirmation, preserving the clone and Bureau data.

**Windows** — Uninstalling requires confirmation and permanently removes
the entire installation directory,
including personal files and Git changes. A separate confirmation deletes
`%LOCALAPPDATA%\Bureau`; otherwise it is preserved. Provider profiles and native
sessions are not removed. Uninstall refuses paths containing filesystem links;
resolve those manually before retrying.

To reinstall, use the [online command](install.md)
or a copy of the installer saved outside the removed directory: both ask
for the port and installation directory. If data was preserved, Enter keeps
the saved port.

If you no longer use the local CA, remove it from each device’s trust store.
