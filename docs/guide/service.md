# Run the service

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

## Data and backups

Bureau stores settings, job data, uploads, credentials and TLS material in
`~/.bureau` on Linux or `%LOCALAPPDATA%\Bureau` on Windows.

> [!NOTE]
> **That directory alone is not a complete backup.** Copilot, Claude and Codex
> keep native session history in their own profiles. Back up those profiles
> and your projects separately. Protect backups as carefully as the machine itself.

## Uninstalling and reinstalling

**Linux** — Uninstalling removes the service and Python environment after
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
