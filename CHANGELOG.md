# Changelog

All notable user-facing changes to Bureau will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.8.0] - Initial public release

### Added

- Self-hosted web interface for one user on a trusted LAN, with HTTPS on a configurable port (default `7891`).
- GitHub Copilot, Claude, Codex, Antigravity and Copilot Studio in one interface, with a feature comparison in Settings.
- Native session history for Copilot, Claude and Codex. Copy or forward Copilot and Claude chats between projects or Bureau instances without moving project files.
- Background jobs that continue while the browser is closed and the service is running. Install Bureau as a web app and opt into Web Push for job results and questions from Copilot and Claude.
- Session inspector with Git changes, tool activity and queued messages. Depending on the provider, use interactive prompts, rewind, image generation, MCP servers, skills and plugins.
- [English](README.md) and [Italian](README-it.md) guides, interface and interactive tour. Try the tour without a provider account or sending a prompt.
- Linux systemd service and Windows scheduled task. Installers detect Copilot and Claude CLIs and install the corresponding SDKs automatically.
- Fresh installs use the latest stable GitHub Release; existing clones use the checked-out revision. Review and confirm stable updates in Settings or update from the terminal while stopped.
