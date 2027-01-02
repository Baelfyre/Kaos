# Kontrolled Kaos v1.15.0 Plugin Distribution and Use Terms

**Status:** `CANDIDATE_TERMS_FOR_V1_15_0_RELEASE_REVIEW` (source/plugin distribution terms for release review; not legal advice, not self-issued Governor clearance, and not publication authority).

The public product and repository identity is **Kontrolled Kaos** at [Baelfyre/Kaos](https://github.com/Baelfyre/Kaos). Compatibility identifiers (`orchestra`, `conductor@orchestra`, `ORCHESTRA_*`) remain in selected plugin/environment names for backward compatibility and do not denote a separate service operator. The historical v1.12.0 draft ([V1_12_0_PLUGIN_TERMS_DRAFT.md](V1_12_0_PLUGIN_TERMS_DRAFT.md)) is preserved unchanged as a historical record.

## 1. Product Scope and Distribution Status

Kontrolled Kaos is a locally installed AI-assisted project-development plugin and skill/workflow framework distributed as source and host plugin metadata from [Baelfyre/Kaos](https://github.com/Baelfyre/Kaos).

- **No hosted service or store distribution:** This v1.15.0 release scope includes no Kontrolled Kaos-operated SaaS backend, no user accounts, no subscriptions or payments, and no Apple App Store or Google Play distribution.
- **Release status:** The latest verified published GitHub Release remains `v1.14.0` until an exact-head `v1.15.0` candidate is authorized, merged, tagged, and published. These terms do not by themselves announce or authorize v1.15.0 publication.
- **Host maturity boundaries:** Installation mechanisms and active runtime continuity differ across hosts (Antigravity and Codex supported; Claude Code packaging supported with `SCAFFOLD_ONLY` runtime continuity; other IDE adapters scaffold-only). See [installation](../setup/INSTALLATION.md) and [compatibility](../setup/COMPATIBILITY.md).

## 2. Source License and Warranty Disclaimer

Repository source files, skills, scripts, and documentation are licensed under the root [`LICENSE`](../../LICENSE) (MIT License) unless otherwise noted for specific attributed third-party references or development tools in [third-party provenance](../THIRD_PARTY_PROVENANCE.md) and [v1.15.0 rights and compliance note](../releases/v1.15.0-rights-and-compliance-note.md).

The MIT License permission grant, copyright/permission notice conditions, and "AS IS" warranty disclaimer and limitation of liability govern redistribution and use as written. These terms do not replace the MIT License with paid SaaS warranties, mandatory user accounts, payment clauses, or arbitration clauses that do not exist in this project.

## 3. Host Integrations and User Responsibilities

Users select and operate their own compatible AI host or IDE, model provider, network configuration, and workspace permissions.

- **Independent third-party host/provider terms:** Selected AI hosts, IDEs, model providers, and GitHub operate under their own separate terms of service, pricing, security controls, and privacy policies. Kontrolled Kaos grants no rights or licenses to any third-party host, model, or external service.
- **User operational responsibility:** Users remain responsible for tool/command permissions granted in their host, reviewing generated code or edits before commits, merges, deployments, or destructive operations, and complying with applicable laws and third-party terms for their own repositories and outputs.
- **Advisory nature:** Kontrolled Kaos specialists, prompts, and validation scripts provide structured guidance and local checks only; they do not substitute for independent engineering, security, or legal judgment.
- **No claim over user repositories:** Using Kontrolled Kaos does not transfer ownership of a user's project repositories, inputs, or work product to Kontrolled Kaos.

## 4. Supplemental Reference Registry and Third-Party References

The v1.15.0 adaptive supplemental reference feature (`scripts/supplemental_reference.py`) reads public `REFERENCE_ONLY` UI/UX guidance metadata and snapshots from `Baelfyre/Kaos-Supplemental-UI-UX-Registry` at runtime unless `--offline` is selected.

- **Not bundled:** Registry guidance records are not bundled into the Kontrolled Kaos repository or plugin package; validated snapshots are cached locally on the user's machine (`~/.kaos/references/supplemental-v1.json` by default).
- **Untrusted advisory data:** Supplemental reference snapshots (whether `DRAFT` or `ADOPTED`, including `partial` or `teaser_only` labels) remain strictly `REFERENCE_ONLY` advisory material. They do not create execution authority, compliance guarantees, or third-party license grants.
- **Independent source verification:** Supplemental records and cited external repositories or online links are provided for design reference only, without implying upstream endorsement or copied third-party code. When current, normative, or licensing accuracy matters, users must consult the original external sources directly and evaluate third-party terms on their own responsibility.

## 5. Data Handling and Privacy

Kontrolled Kaos v1.15.0 operates no Kaos-owned backend or telemetry server. Network behavior of optional GitHub-backed tools (including `scripts/supplemental_reference.py`, `scripts/compliance_registry.py`, `scripts/check_for_updates.py`, and opt-in `scripts/utm_enhancement.py --verify-ci`), local cache/adaptive storage files, retention limits, and the independent host/AI provider boundary are described in [V1_15_0_PLUGIN_PRIVACY_AND_DATA_HANDLING.md](V1_15_0_PLUGIN_PRIVACY_AND_DATA_HANDLING.md) and [V1_12_1_UTM_PUBLIC_GITHUB_API_ADDENDUM.md](V1_12_1_UTM_PUBLIC_GITHUB_API_ADDENDUM.md).

## 6. Updates, Changes, and Support

- **Updates:** Plugin and repository updates occur only through explicit user/host update or refresh procedures ([host updates](../setup/HOST_UPDATES.md) and [installation](../setup/INSTALLATION.md)); repository metadata changes do not silently mutate an installed host plugin.
- **Project homepage and issue tracker:** [Baelfyre/Kaos](https://github.com/Baelfyre/Kaos).
- **General public support:** The owner selected [GitHub Discussions](https://github.com/Baelfyre/Kaos/discussions) for public general support. Public Discussions and Issues are not confidential channels; do not post credentials, access tokens, private business records, or personal data. No separate owner-operated private support portal or dedicated support mailbox is included in this source-only release.

## 7. Review Boundary

These terms are scoped accurately to the verified v1.15.0 source/plugin release model for Governor and owner review. Unresolved carried-forward naming/brand and operator-jurisdiction items are documented in [v1.15.0-rights-and-compliance-note.md](../releases/v1.15.0-rights-and-compliance-note.md) and [V1_15_0_PLUGIN_PRIVACY_AND_DATA_HANDLING.md](V1_15_0_PLUGIN_PRIVACY_AND_DATA_HANDLING.md). This document does not grant legal clearance or authorize release publication.
