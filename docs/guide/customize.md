# Customize

## Language, themes and animations

In **General → Instance language** choose Italian or English. In **Themes** adjust palette, accent, background, glass surfaces and the watermark logo. For messages and indicators choose smooth, lively, bouncy or instant transitions. Bureau also respects the system’s reduced-motion setting.

In **Provider for service tasks** choose separately who generates titles and commit messages. The latter also generates release notes. You can set a language different from the interface’s. Requests use separate conversations.

## MCP servers, skills and plugins

In **General → Available MCP servers → Add server** enter a name and a JSON configuration. For local stdio specify `command`, `args` and optionally `env`; for Streamable HTTP use `type: "http"`, `url` and optional headers. Enable only trusted servers and make sure the chat’s mode allows MCP.

Use HTTPS for remote servers. With Copilot in Agent or Autopilot, mention `#server-name` to select the servers for the turn. Without a selection all enabled ones apply. Ask does not use them.

In **Available skills and plugins** select the extensions for upcoming Copilot sessions, even outside Bureau. To add a skill give an HTTPS URL to `SKILL.md` or an absolute path on the server. Check the source before installing it. Codex and Antigravity follow their own native configuration.

## Statistics, credits and cache

Open **Settings → Usage**. Tell apart the Copilot account’s monthly quota from the daily usage recorded on the computer. For Codex check global usage and any limits reported by the account. Token and cache details are available on replies for turns recorded by Bureau. For Claude check the plan limits, updated after each turn; they require a Claude subscription. Local statistics are not an invoice: a zero may mean no events were recorded.

In a Copilot reply’s details, credits refer to the turn. The cache percentage shows how many input tokens were read from the cache, not the monetary discount. Missing data is not the same as zero. During work the available context may appear only temporarily.
