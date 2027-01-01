# Customize

## Find a setting

**Settings** opens on an index of eight pages. Each entry shows the current state of its page, for example the active agents or the installed version. Type in **Search** to go straight to a single setting. On a phone the page slides over the index.

| Page | What you find |
| --- | --- |
| **Appearance** | Palette, background, animations, watermark logo, language |
| **Notifications** | Push notifications on this device |
| **Agents** | Active agents, Claude in the browser, Claude suggestions, Direct Line secret, feature comparison, temporary root access |
| **Usage** | Quotas, plan limits and local statistics |
| **Tools** | MCP servers, skills and plugins |
| **Git and titles** | Who writes titles, commits and release notes; default GitHub account |
| **Access and devices** | CA certificate, chat transfers between instances |
| **Service** | Updates, restart, logs, versions, interactive guide |

<p align="center">
  <img src="../screenshots/settings-en.gif" width="840" alt="Animated demo: open Settings, check Claude’s plan limits on the Usage page, then search for background and jump to that setting.">
</p>

## Language, themes and animations

In **Settings → Appearance** choose the palette and accent color, the background and glass surfaces, the watermark logo and the **Instance language**, Italian or English. Under **Animations** choose **Off / Instant**, **Soft and subtle**, **Vivid and bright** or **Elastic (Spring)**. Bureau also respects the system’s reduced-motion setting.

In **Settings → Git and titles → Titles, commits, and release notes** choose the provider that writes them. You can set a language different from the interface’s. Requests use separate conversations.

## MCP servers, skills and plugins

In **Settings → Tools → MCP servers** select **Add server** and enter a name, then choose **HTTP** for a URL, **stdio** for a local command or **JSON** for every option. In JSON, local stdio takes `command`, `args` and optionally `env`; Streamable HTTP takes `type: "http"`, `url` and optional headers. Enable only trusted servers and make sure the chat’s mode allows MCP.

Use HTTPS for remote servers. With Copilot in Agent or Autopilot, mention `#server-name` to select the servers for the turn. Without a selection all enabled ones apply. Ask does not use them.

In **Settings → Tools → Skills and plugins** select the extensions for upcoming Copilot sessions, even outside Bureau. To add a skill, give an HTTPS URL to `SKILL.md` or an absolute path on the server. Check the source before installing it. Codex and Antigravity follow their own native configuration.

## Statistics, credits and cache

Open **Settings → Usage**. Tell apart the Copilot account’s monthly quota from the daily usage recorded on the computer. For Codex check global usage and any limits reported by the account. Token and cache details are available on replies for turns recorded by Bureau. For Claude check the plan limits, updated after each turn; they require a Claude subscription. Local statistics are not an invoice: a zero may mean no events were recorded.

<p align="center">
  <img src="../screenshots/usage-en.png" width="840" alt="Usage page with the monthly GitHub Copilot quota and the daily credits recorded locally">
</p>

In a Copilot reply’s details, credits refer to the turn. The cache percentage shows how many input tokens were read from the cache, not the monetary discount. Missing data is not the same as zero. During work the available context may appear only temporarily.
