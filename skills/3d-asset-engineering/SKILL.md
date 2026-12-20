---
name: 3d-asset-engineering
description: Plan or review 3D modeling, AI-generated 3D assets, CAD or DCC workflows, real-time scenes, export formats, asset manifests, performance, or accessible 3D interactions. Use when a project needs a 3D asset pipeline, artifact handoff, stack choice, or destination validation.
---

# 3D Asset Engineering

Use this cross-specialist workflow reference to plan, produce, integrate, or review 3D models and related digital artifacts. It does not create a new decision authority, require a specific tool, or add a runtime dependency.

## Start with the deliverable

1. State what the user must receive: a still image, editable source model, static mesh, animated asset, CAD/product model, procedural asset set, or interactive scene.
2. Identify the destination application or runtime, target devices, existing project stack, required fidelity, and whether the result must be editable or reproducible.
3. Prefer a still image or existing 2D representation when 3D interaction adds no user value.
4. Use [STACK_SELECTION_GUIDE.md](STACK_SELECTION_GUIDE.md) when choosing authoring tools, interchange formats, renderers, or delivery paths.
5. Use [EXECUTION_FLOW.md](EXECUTION_FLOW.md) to sequence applicable work from P0 through P7.
6. Use [ENGINEERING_STANDARDS.md](ENGINEERING_STANDARDS.md) to separate named format requirements from project contracts and optional heuristics.

## Keep ownership with the existing roles

- **Conductor** selects and sequences the route.
- **Steward** resolves product intent, requirements, and acceptance criteria when those are unclear.
- **Clockwork** validates technical feasibility, asset-pipeline boundaries, interoperability, and stack selection.
- **Cloak** owns visible hierarchy, controls, responsive behavior, and accessibility for interactive 3D experiences.
- **Ponytail** implements accepted code and integration contracts.
- **Overseer** owns validation strategy and evidence.
- **Scribe** records verified decisions and handoff facts when durable documentation is required.
- **The Governor** reviews legal, privacy, licensing, or provider-policy questions only when triggered. **Cipher** joins only when security or privacy controls are implicated.

This reference coordinates those owners; it does not replace them or make every role necessary for every asset.

## Preserve evidence and limits

- Inspect the destination, current repository stack, and existing asset conventions before selecting tools or formats.
- Keep the authoring source separate from the exported delivery artifact when the project needs editability.
- Record units, axis convention, scale, required format extensions, material assumptions, and destination support.
- Treat AI generation as an optional input method. Inspect the mesh, unseen surfaces, textures, and export in the actual destination.
- Keep asset budgets project-specific. Do not invent universal polygon, texture, draw-call, frame-rate, or file-size limits.
- Do not claim “game-ready,” “CAD-accurate,” “accessible,” or “production-ready” without evidence for the stated target.
- Treat supplemental registry material as reference-only. Verify the exact source and target compatibility when a claim is normative or current.

## Required handoff

Return a compact record of:

- requested deliverable and destination;
- chosen authoring, interchange, runtime, and optional texture/material stack;
- why the choices fit the existing project;
- source and exported artifact paths;
- coordinate system, units, scale, and relevant settings;
- target-specific geometry, texture, performance, and accessibility checks;
- observed validation results, known limitations, and any unresolved decision.

A review or successful export does not authorize a dependency change, release, deployment, or external publication.
