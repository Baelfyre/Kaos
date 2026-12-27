# 3D Asset Execution Flow

P0 through P7 is a complete workflow model. Conductor activates only the stages that matter for the requested asset and records a reason when a stage is not applicable. A static icon does not need rigging; a character that must deform does.

| Phase | Work | Primary owner | Exit evidence |
| --- | --- | --- | --- |
| **P0 — Intake** | Define user purpose, deliverable type, destination, editability, precision, interaction, audience, and acceptance criteria. Identify unknowns that could change the format or stack. | Conductor; Steward when intent or acceptance is unresolved | A bounded asset brief with observable acceptance criteria |
| **P1 — Stack and format** | Inspect the current project and target. Compare authoring, interchange, rendering, and packaging choices. State why the smallest compatible path fits. | Clockwork for technical validation and final stack; Steward for a requirements-fit shortlist | A stack decision with compatibility evidence and unresolved facts |
| **P2 — Source preparation** | Gather reference inputs, source files, constraints, and provenance needed by the task. Keep generator/tool versions and prompts when AI generation is used. | Asset author; Governor only when a legal, licensing, privacy, or provider-policy trigger exists | A traceable source set and declared assumptions |
| **P3 — Shape and geometry** | Block out scale and silhouette, inspect all sides, then choose mesh/CAD/procedural structure for the actual use. Apply retopology only when it serves the target. | Asset author; Clockwork if pipeline/architecture boundaries change | Geometry passes target-specific shape, dimension, topology, and transform checks |
| **P4 — Surface and motion** | Build materials, UVs, textures, lighting, camera, rigging, and animation only as required. Keep texture color-space and material channel meanings consistent with the destination. | Asset author; Cloak for visible interactive experience decisions | Material/render/animation checks pass in a neutral inspection view and the intended presentation |
| **P5 — Export and integration** | Export the selected format, include required dependencies, load it in the destination, and integrate it behind the existing application boundary. | Ponytail for code/integration; asset author for DCC export | Target import succeeds with expected scale, orientation, appearance, and controls |
| **P6 — Validation** | Check functional behavior, visual output, supported devices, performance envelope, accessibility alternatives, and known unsupported features. Bind results to the exact asset and application revision. | Overseer; Cloak for UX/accessibility evidence; relevant technical owners for domain checks | Recorded exact-target results; no unsupported quality claim |
| **P7 — Package and handoff** | Deliver the named source and export artifacts, preview, manifest, build/export settings, and concise limitations. Ensure links and dependencies resolve from the package. | Asset author; Scribe when durable project documentation is required | A receiver can identify, open, review, and reproduce the accepted artifact within stated limits |

## Phase boundaries

- A user-approved brief is not a stack decision. A stack shortlist is not technical approval.
- Technical selection is not proof that an asset imports or performs correctly.
- A render is not proof that its source mesh is editable, dimensionally correct, or animation-ready.
- Automated validation is not a visual review.
- Passing checks do not grant permission to add a dependency, release, deploy, publish, or change protected policy.

## Stage exit record

For each applicable phase, record only decision-changing evidence:

- phase and owner;
- input identity and current revision;
- decision or result;
- artifact path or check output;
- unresolved condition and next owner, if any.

Use NOT_APPLICABLE with a short reason for skipped phases. Keep UNKNOWN when evidence is missing; do not invent a value to force progression.
