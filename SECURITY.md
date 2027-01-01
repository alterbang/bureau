# Security Policy

## Scope and Threat Model

Keep Bureau on a trusted private LAN and restrict its HTTPS port to your own
devices. The login protects a single account. Anyone who can use that account
can ask agents to act with the privileges of the operating system user running
Bureau.

- **Permissions.** Agent and Autopilot can run commands and change files
  without asking you first. Only enable trusted MCP servers, skills and
  plugins. Changes to CLI skills and plugins can affect other projects too.
- **Temporary root access.** While [root access](docs/guide/service.md#temporary-root-access)
  is active, agents in every chat can run commands as root or administrator, and
  can make that access permanent. On Linux and macOS the system password is
  passed to `sudo` and never stored; on Windows you confirm a UAC prompt. This limits mistakes; it does not contain a hostile agent, which runs
  as the same user as Bureau.
- **Stored data.** Bureau stores a password hash, not the password. Protect
  the service account and its backups. The keys for encrypted Direct Line
  secrets and transfer tokens live in the same user profile. MCP settings
  can contain credentials in plain text.
- **Network traffic.** Hosting Bureau does not make provider requests offline.
  Prompts, code and tool output may be sent to the provider. Release checks
  contact GitHub. Review your providers' data retention and sync settings.
- **Certificates and transfers.** Share only the [public CA certificate](docs/guide/connect.md),
  never its private key. [Session forwarding](docs/guide/sessions.md#forward-sessions-between-instances)
  does not verify the receiving server's certificate. An impostor on the
  network could intercept both the shared token and the chat history.
- **Images.** Local chat images require authentication. External images load
  directly in your browser, so their hosts can see your IP address.
- **Notifications.** Push messages are encrypted, but the push service sees
  delivery metadata. Folder names, titles and message previews can appear on
  a locked screen, even after logout. Disable push on each device you stop using.

## Reporting a Vulnerability

**Please do not open public GitHub issues for security vulnerabilities.**

Use GitHub's [Report a vulnerability](https://github.com/alterbang/bureau/security/advisories/new)
form in the **Security** tab. If that channel is unavailable, do not post
the report in a public issue.

When reporting, include:
- A clear description of the issue and affected component.
- Steps to reproduce using synthetic/minimal examples (never include personal
  session transcripts, `bureau.db`, `searchindex.db`, `bureau_auth`, `bureau_secret`, private keys,
  or tokens).
- Bureau commit/tag and operating system.
