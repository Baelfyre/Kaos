# Compatibility

The latest published GitHub source/plugin release is [Kontrolled Kaos v1.12.1](https://github.com/Baelfyre/Kaos/releases/tag/v1.12.1), at commit `e7e8d9ddff4f1147fbd5d4963b991124180d6b44`. The current source package is a **v1.12.3 maintenance candidate** (skipping v1.12.2 by owner choice), not yet a published v1.12.3 release. See [candidate scope](../releases/v1.12.3-maintenance-release-candidate.md).

The candidate preserves existing host-maturity classifications and the default route-only MCP path. Its optional host-native Scribe bridge is **fail-closed and disabled** because repository-only read isolation has not been qualified. Neither the source bump nor CI tests establish a live Scribe execution receipt.

Host capability, package/version parity, validation success, and release publication remain non-authorizing and do not grant runtime, provider-selection, deployment, or policy authority.

Scaffold-only hosts are not full support claims. Promotion requirements and graduation order live in `docs/project/SCAFFOLD_ADAPTER_GRADUATION_CRITERIA.md`.

## Kaos host entry points

| Host | Public invocation | Package identifier | Qualification boundary |
|---|---|---|---|
| Codex | `$kaos` | Existing `conductor@orchestra` keys retained | Isolated local marketplace discovery and installation are verified; conversational `$kaos` invocation remains unverified. |
| Antigravity | `/kaos` | `kaos` | Non-strict validation discovers 15 skills; strict mode exits with three repository-layout warnings. Interactive invocation remains unverified. |
| Claude Code | `/kaos:conductor` | `kaos@orchestra` | Strict package validation passes; interactive invocation remains unverified. Plugin namespace is part of the command. |

The forms above are host-specific. Bare `/kaos` is not the Claude Code plugin command, and `@Kaos` is not claimed without a host surface that documents and verifies @-mention invocation. Manifest validation proves package structure, not an interactive host run.

Cursor, Windsurf, VS Code, JetBrains, Zed, and Neovim package names remain scaffold-only. GitHub Copilot's adapter probe still records its host surfaces as `AVAILABLE_NOT_YET_VERIFIED`; this rebrand registers no Copilot `@Kaos` alias.

| Host | Runtime Adapter | Status | Notes |
|---|---|---|---|
| Codex | `codex` | Supported | Marketplace-first, with repo-local fallback. Accepted R7 same-host and cross-host continuity evidence is merged and verified. |
| Claude Code | `claude-code` | Supported packaging/integration; runtime continuity `SCAFFOLD_ONLY` | Marketplace metadata and package/contract compatibility are verified. Active runtime continuity is not claimed. |
| Antigravity | `antigravity` | Supported | Plugin install path remains host-native. Accepted R7 same-host and cross-host continuity evidence is merged and verified. |
| Cursor | `cursor` | Scaffold-only | Runtime adapter exists; packaging surface remains scaffold-only. |
| Windsurf | `windsurf` | Scaffold-only | Runtime adapter exists; packaging surface remains scaffold-only. |
| VS Code | `vscode` | Scaffold-only | Shared VS Code-family runtime adapter and packaging scaffold. |
| VSCodium | `vscode` | Scaffold-only | Reuses the VS Code-family runtime adapter and scaffold packaging path. |
| JetBrains | `jetbrains` | Scaffold-only | Runtime adapter exists; plugin surface remains scaffold-only. |
| Zed | `zed` | Scaffold-only | Runtime adapter exists; packaging surface remains scaffold-only. |
| Neovim | `neovim` | Scaffold-only | Runtime adapter exists; packaging surface remains scaffold-only. |
| Local AI systems | manual | Supported | Load selected Markdown and supporting files manually. |

Repository CI and deterministic host-reliability fixtures prove repository contracts only. They are not live installed-host evidence. Accepted R7 records are reconciled separately in `docs/validation/R7_LIVE_INSTALLED_HOST_VALIDATION_EVIDENCE.md`; the fixture remains pending/empty by design.

The repository does not guarantee automatic discovery in every IDE or model runtime. Use the adapter templates, packaging scaffolds, and runtime documentation when host behavior is uncertain.
