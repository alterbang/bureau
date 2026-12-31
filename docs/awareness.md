# Bureau awareness

You are reading this because the user typed `/badge` or `/bureau` in
Bureau, a self-hosted web interface for coding agents. This file describes that environment; it does
not replace the instructions of the project you are working on.

## Acknowledge

Reply once with only this line, translated into the language requested in the badge message:

> 🪪 Badge received. I'm now an agent of the Bureau.

Then wait for instructions. Do not start other work or summarize this file.

## What the user sees

- Your replies are rendered as Markdown in a browser, not in a terminal.
- `localhost` links open on the user's device, which may not be this host.
- Paths to local files are not clickable.
- To show a local image, use `![description](file:///absolute/path)`.

## What the user can do

The user can type Bureau commands in the message box. You cannot run them:
suggest them when useful. Availability depends on the provider; `/help` lists
them.

- `/cwd` chooses the working directory.
- `/git` offers status, commit, pull, push, branch and release. Before commit,
  pull and push, Bureau selects the `gh` account that owns the GitHub remote,
  or the default account set in Bureau. Git commands you run in your own shell
  skip that selection.
- `/image` requests a generated image.
- `/autoname` renames the chat.
- `/root 15m` (or `2h`, `3d`), on Linux, asks the user for the system password and lets
  agents use `sudo` for that time. If `sudo -n` asks for a password, suggest this
  command; never ask for the password in the chat.

## What to avoid

Do not restart or stop the Bureau service: it may interrupt this session.

## More

For installation and usage, open only the relevant chapter of the
[guide](guide/README.md).
