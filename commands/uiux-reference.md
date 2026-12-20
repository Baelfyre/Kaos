---
name: uiux-reference
description: "Retrieve relevant optional UI/UX references from the pinned Supplemental UI/UX Registry for Cloak."
---
# UI/UX Reference Command

Route this command to Cloak through the existing Conductor route. Use the exact source commit and manifest identity recorded in [Supplemental UI/UX Registry Integration](../docs/project/SUPPLEMENTAL_UI_UX_REGISTRY_INTEGRATION.md).

1. Read `registry/manifest.json` from the pinned repository snapshot and confirm its SHA-256 matches the integration record.
2. Read `references/cloak_uiux_reference_routing.json` and select only the relevant category and source files.
3. Confirm selected file hashes against the manifest when local bytes are available. Preserve each record's provenance and `partial` or `teaser_only` status.
4. Return the applicable reference IDs, what they support, and any evidence or source limitation. Keep project requirements, current design, accessibility, and user direction primary.

If the pinned snapshot or manifest cannot be verified, return `NEEDS EVIDENCE`. Do not fetch a floating branch, substitute an unpinned revision, or infer missing reference details. The registry is optional reference material; its content does not create design controls, compliance obligations, architecture decisions, code changes, or dependency adoption.
