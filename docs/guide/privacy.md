# What runs locally

**Your browser connects directly to Bureau.** You don’t need to enable [Copilot CLI Remote](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/steer-remotely), [Claude Code Remote Control](https://code.claude.com/docs/en/remote-control), or [Codex remote access in the ChatGPT app](https://learn.chatgpt.com/docs/remote-connections).

**You host the interface, not the models.** Bureau uses your existing
provider accounts and tools. Provider charges and usage limits still apply.
Agents can run commands and edit files with the permissions of the user
running Bureau. [Read the security and privacy notes](../../SECURITY.md).

Bureau doesn’t sync your chat history to the cloud. Your provider still
processes your requests under its own privacy policies, and its own sync
settings still apply. For example, [Copilot CLI session syncing](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/session-data#session-syncing)
is separate from remote control.

## On your phone or a second computer

Install Bureau on your phone as a **progressive web app (PWA)**, straight
from your browser. [Web Push notifications](connect.md#mobile-app-and-notifications)
let you know when a task ends or Copilot, Claude or Codex needs your input,
**even when the app is closed**.

**[Take a session to another Bureau](sessions.md#forward-sessions-between-instances).**
Forward a Copilot or Claude session directly to another instance on your
private network and pick up the conversation there, without exporting it
by hand.
