# Your first chat

The interactive guide opens on your first sign-in in each browser profile.
Press Esc to leave it, or replay it from
**Settings → Service → Start the interactive guide**. It sends no prompts.
Switch between English and Italian in **Settings → Appearance → Instance language**.

1. Check that your provider is enabled in **Settings → Agents**.
   Restart the service if prompted. **Feature comparison** shows which
   modes and tools each provider supports, including disabled providers.

2. In the left sidebar, choose a provider, model and mode. Switching
   providers starts a separate chat. Use **New chat** to start another
   conversation with the same provider.

3. Type `/`, or select the **/** button, for available commands and `@` to mention a project file. If `/cwd` is available, use it to choose
   your project folder. Then try asking: *How do I run this project’s tests?*

Open the **Session inspector** on the right to see Git status, tools used
and queued messages. Select a section heading to expand or collapse it.
Your browser remembers each section's state. Find a conversation again under
**Folders** or **History**. **Search**, in the sidebar, finds words in the titles and messages of all chats and opens the exact message. When there are unread replies, a row above the list filters both views to those chats.

<p align="center">
  <img src="../screenshots/search-en.png" width="840" alt="Search results for trail, grouped by chat, with the matching words highlighted">
</p>

For GitHub Copilot, **Session instructions** lists the files reported by the
SDK at the end of the last completed turn in Bureau, in the SDK's merge order.
The list shows paths, not file contents.

Avoid using the same session in Bureau and the CLI at once.
**Delete** removes the native history, not just the sidebar entry.

Copilot’s **Fusion (Auto)** and **Fusion High (Auto)** are experimental.
High can use more credits. Agent permissions vary by provider and are not
a sandbox. Work only in trusted folders and review changes.
Claude’s **Accept edits** mode writes files in the project folder without
asking, and asks before shell commands, MCP tools and files elsewhere. In
**Auto**, Claude checks each action itself; models without Auto support ask
before writes and commands instead. Each approval applies to one invocation.

For Codex, **Agent (request approval)** starts read-only and lets you decide
whether to grant the access Codex requests. Standard **Agent** runs without a
sandbox. During a turn, steer the current task or queue a separate message.
The available reasoning levels depend on the selected model.

For Claude, Codex and GitHub Copilot, the circle below the composer shows context usage
after each turn when available, and turns orange from 80%. Select it for a breakdown if the model provides one.

## Tell the agent about Bureau

Agents do not know they are running in Bureau. Type `/badge`,
or its synonym `/bureau`, or select **Start session in the Bureau** in an empty chat
(hidden when the chat works in Bureau's own folder),
to send a short introduction that points the agent to
[docs/awareness.md](../awareness.md). The agent replies and waits for your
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
same Claude account, then turn on **Settings → Agents → Claude in the
browser**. It is off by default: in Agent and Auto, Claude can act on sites
where you are signed in without asking.

After a Claude turn, a suggested next message may appear above the composer: tap
it, or press Tab in the empty composer, then edit or send it. Turn it off in
**Settings → Agents → Claude suggestions**.

## Slash commands and the project

Type `/` for the suggestions available in the chat or `/help` for the list. With GitHub Copilot the suggestions include its own commands and the enabled skills. With `/cwd`, or by selecting the folder name below the composer, open the project picker. If the chat cannot change folder, as with a Claude chat already started or with Antigravity, the picker opens a new chat in the folder you choose. If the provider allows the change, `/cwd path` sets the directory directly. Check the path before asking for edits.

When work is done, `/autoname` generates a title using up to 24 recent text messages (12,000 characters). The content is sent to the provider chosen for titles, which may differ from the chat’s agent.

## Messages, quotes and attachments

With **Attach file** add material to the request if the provider supports it. Say what to check, for example “Compare these two screenshots”. Verify what you send to the provider, especially if the files contain private data.

Select **⋯** next to a reply, long-press it or open its context menu to copy the original text or insert it into the draft as a Markdown quote. The eye menu shows or hides the activity, tools and reasoning details that are available: it changes the view, not the agent’s work.
