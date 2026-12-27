# Set up your providers

Set up at least one provider as the user who runs Bureau. GitHub Copilot
is optional. If you installed the Copilot or Claude CLI **after** Bureau
and its SDK is missing, [stop Bureau and rerun the installer](service.md)
so it can detect the CLI and add the SDK.

| Provider | Setup on the computer running Bureau |
| --- | --- |
| GitHub Copilot | Install [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/overview) and sign in. |
| Claude | Install [Claude Code](https://code.claude.com/docs/en/setup) and sign in with `claude auth login`. If set for the service, `ANTHROPIC_API_KEY` takes precedence. |
| Codex | Install [Codex CLI](https://developers.openai.com/codex/cli/) with `app-server` support and run `codex login`. |
| Antigravity | Install the [Antigravity CLI](https://antigravity.google/docs/getting-started?tab=cli) and run `agy acp --login`. Agent mode automatically approves commands and file edits. |
| Copilot Studio | Save a Direct Line secret in **Settings → General**. Bureau uses the European endpoint. |

**To add a provider**, create a module in `providers/` and declare its
capabilities in the [provider registry](../../providers/registry.py).
Bureau uses those capabilities to show the controls each provider supports.
