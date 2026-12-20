# Supplemental UI/UX Registry Integration

## Source snapshot

The Supplemental UI/UX Registry is a separate reference repository:

- Repository: `Baelfyre/Kaos-Supplemental-UI-UX-Registry`
- Registry ID: `kaos.supplemental-uiux-reference-registry`
- Registry version: `0.1.0`
- Source state: `DRAFT`
- Authority: `REFERENCE_ONLY`
- Pinned source commit: `870ed16f48fda416a370db24dbe059b011cf291d`
- Pinned manifest SHA-256: `7ca7377e8b0a122fb6a0ca15b2132c8b31c0d213ab200e56b9a325be5750925f`
- Inventory: 19 JSON records, comprising 17 topic references, an online-source catalog, and a routing map.

The source pin is a content-addressed Git commit. It is not an immutable Registry release or a Kaos compliance authority. Kaos does not install, vendor, or automatically synchronize these references.

## Routing and access

The explicit `/uiux-reference` command routes to Cloak using the existing UI/UX specialist. Conductor retains route ownership. For material UI/UX work, Cloak may also consult the reference shelf when a relevant category can reduce uncertainty; routine review does not require loading it.

At the pinned commit, read `registry/manifest.json` first, then `references/cloak_uiux_reference_routing.json`. Select only category-matched reference files. Confirm each path and SHA-256 against the manifest when bytes are available locally. Use `references/cloak_uiux_online_sources.json` only as a pointer to sources, and recheck the actual source when current or normative accuracy matters.

If the pinned snapshot cannot be accessed, a file is missing, or a hash differs, report `NEEDS EVIDENCE`. Do not silently fall back to a floating `main` branch or newer snapshot. A registry update requires a deliberate Kaos integration change that records its exact new commit and manifest digest.

## Design and governance boundary

References are optional and adaptable. Keep them subordinate to the user's goal, current product language, accessibility requirements, platform constraints, and approved design decisions. Do not apply patterns mechanically or create a new layer of design controls. A source excerpt, example component, numeric heuristic, repository, or listed library is not a compliance requirement, design approval, or dependency request. Preserve `partial` and `teaser_only` labels and never infer omitted details.
