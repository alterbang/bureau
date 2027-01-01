# While an agent works

Jobs run on the server, so you can open another chat in the meantime. Here
Claude is opened while GitHub Copilot keeps working.

<p align="center">
  <img src="../screenshots/switch-en.gif" width="840" alt="Ask Copilot to add an export button, choose both GPX and GeoJSON when prompted, then open the Claude session below it. Copilot’s green indicator stays on.">
</p>

## Questions, plans and interrupting

When the agent is waiting for an answer, pick one of the options or use the free-text field if there is one. For a plan, review the steps before selecting **Approve and run**. Controls change with the provider and the state of the work.

**Interrupt** asks to stop the activity: wait for confirmation. It does not undo commands that already ran. On Copilot, a confirmed cancellation also discards undelivered questions and messages; if the outcome is uncertain, do not resend the request automatically.

## Steering the turn or queueing

With Copilot, Claude and Codex, **Send now** corrects the direction right away (“Don’t modify the database”). **Queue** adds a follow-up step (“Now run the tests”): it starts only after the previous work succeeds.

You can queue up to five undelivered messages per chat, in insertion order. Both steering and the queue accept text only and are not available while questions or plans are pending. After a restart check the queue: explicitly resume paused items and verify those with an uncertain outcome.

## Session inspector

Use the button in the chat header to open the right-hand panel. **Repository and Git** shows the branch and changed files, including untracked ones. The status refreshes when you open it, when work finishes, and after Git commands or directory changes.

**Tools used** lists the agent’s operations. **Message queue** shows requests waiting. For GitHub Copilot, **Session instructions** lists the instruction files used. If the files you expect do not appear, check the chat’s folder first.

<p align="center">
  <img src="../screenshots/inspector-en.gif" width="840" alt="Animated demo: open the session inspector to see the current branch, modified files and tools the agent used.">
</p>

## Claude limits and background tasks

In **Claude turn settings** set the maximum spend in USD, the maximum turns, a fallback model and extra directories. The values are remembered for the chat and applied to every turn. The spending limit is not a monthly cap.

While it works you can steer the turn with a new message. If delivery is not confirmed, check the conversation before repeating it. Background tasks appear in the progress: use **Stop** to interrupt the selected one. Subagent messages are grouped under the tool that started them.

With a Claude chat open, **Settings → Tools** shows which MCP servers are connected to its session. Enable, disable or reconnect a server for that session without changing the saved configuration.
