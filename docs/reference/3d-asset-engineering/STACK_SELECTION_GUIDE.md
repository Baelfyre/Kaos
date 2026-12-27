# 3D Asset Stack Selection Guide

## Purpose

Choose a 3D workflow from the deliverable and destination. These are candidate stacks, not ranked defaults. Keep the existing application architecture when it already meets the requirement.

## Classify the artifact first

| Deliverable | Primary need | Typical delivery |
| --- | --- | --- |
| Still image or short render | Visual communication | PNG, JPEG, or a project-approved image format |
| Editable model | Continued modeling and revision | Native authoring project plus required exports |
| Static real-time mesh | Fast loading and predictable rendering | glTF 2.0 / GLB when supported by the destination |
| Interactive browser scene | In-browser viewing and controls | Existing web app plus a target-supported 3D renderer and asset format |
| Composed scene, animation, or multi-department pipeline | Layered scene composition and shared look development | USD when the participating tools support the needed schemas and composition behavior |
| Precision product or manufacturing model | Dimensions, product structure, and downstream CAD/CAM use | CAD-native source plus a requested ISO 10303 / STEP profile when the receiver supports it |
| Repeated or parameter-driven assets | Reproducible variations or generated geometry | Existing procedural DCC workflow, then export in the destination format |

A generated preview is not an editable model. A render mesh is not a substitute for dimensionally controlled CAD data.

## Candidate stack patterns

| Project condition | Candidate path | Tradeoff to verify |
| --- | --- | --- |
| General modeling or educational asset authoring | Blender or the team's existing DCC -> native source file -> glTF/GLB for a compatible real-time destination | glTF preserves a defined interchange surface, not every DCC feature or node behavior |
| Existing React application with an interactive model | Existing React stack -> React Three Fiber -> Three.js loader for the selected asset format | Add no separate React stack when the project does not already use React; check the selected package's version compatibility |
| Existing browser app without React | Existing frontend -> Three.js or another already-approved web 3D renderer -> glTF/GLB | Confirm browser, GPU, mobile, loader-extension, and asset-size behavior on target devices |
| Shared scene composition or offline visual production | Existing DCC tools -> USD; add MaterialX or OpenPBR only when a shared material workflow needs them | USD composition and shader interchange depend on the exact schemas, tools, and renderer support |
| CAD or manufacturing handoff | Existing CAD tool -> native source -> specifically requested STEP application protocol and version | Validate dimensions, assemblies, units, tolerances, and receiving-system import; polygon render exports do not preserve all CAD semantics |
| Procedural asset generation | Existing procedural tool (for example Blender Geometry Nodes/Python) -> project-selected interchange format | Record tool/version, inputs, parameters, and random seed where relevant; generated output still needs inspection |
| AI-assisted modeling | Selected generator -> editable DCC cleanup -> destination-specific export | Generator features and output quality vary; no image prompt or marketing label guarantees exact hidden geometry, topology, materials, or compatibility |

Use vendor-owned feature claims only after checking current documentation and plan/version limits. Do not select a renderer because a reference list mentions it.

## Decision order

1. **Destination and purpose:** name the importing application, runtime, platform, and user task.
2. **Hard requirements:** establish whether the artifact needs exact dimensions, animation/deformation, offline rendering, real-time interaction, procedural variants, collaboration, or a screen-reader equivalent.
3. **Source and interchange:** choose an editable authoring source and a separate interchange/delivery format when those needs differ.
4. **Compatibility:** check axis, units, material model, textures, animation, extensions, compression, and importer behavior in the receiver.
5. **Existing stack:** retain the current framework and dependencies when they can satisfy the requirement.
6. **Constraints:** record device/GPU range, package/download limit, expected scene count, accessibility needs, team skills, cost, license terms when applicable, and maintenance ownership.
7. **Evidence:** prototype the smallest representative asset in the actual destination before committing to a broader pipeline.
8. **Selection:** Clockwork validates technical fit and records the final stack. Steward supplies a requirements-fit shortlist when the product choice is unresolved.

Do not add scores into a universal “winner.” Apply must-have gates first, then document conditional fit, cost drivers, dependencies, portability, and unresolved evidence.

## Format guidance

- **glTF 2.0 / GLB:** use for portable real-time asset delivery when the target loader supports the required core features and extensions. The specification uses a right-handed coordinate system, +Y up, +Z forward, and meter units. Validate scale and orientation in the receiving scene.
- **USD:** use when scene composition, layers, variants, references, or a multi-tool production pipeline matter. Set stage up-axis and meters-per-unit intentionally; confirm the consumer supports the features and schemas being used.
- **MaterialX / OpenPBR:** use only when cross-application material/look exchange is a real requirement. They do not guarantee identical rendering across all renderers.
- **KTX 2.0:** consider for GPU-oriented texture packaging only when the target renderer/loader supports the required KTX2 and glTF extensions. Preserve a usable source texture when project workflow needs it.
- **STEP / ISO 10303:** select the application protocol and version for the receiving CAD/product-data workflow. Do not route precision engineering through a display-only mesh.
- **Native source:** retain the native authoring file when editability, reconstruction, or future export is required. State when the handoff contains only a flattened export.

## Web-specific selection

- Use the application's existing renderer and framework where possible.
- Choose Three.js directly for a non-React app; choose React Three Fiber only when its declarative model fits an existing React application.
- Treat WebGPU as a target-specific option. Check current browser/device coverage and provide a tested fallback when the product's support envelope requires one.
- Load only required asset extensions and decoder paths. A loader's supported extensions are not automatically supported by every asset or build.
- Set a project-specific performance envelope from supported devices and observed content. Measure transfer size, decode time, GPU memory, frame time, and interaction responsiveness where relevant.

## Output of stack selection

Record: deliverable, target, authoring source, interchange/export format, renderer/runtime, optional material/texture tools, compatibility evidence, requirements gates, cost and support concerns, portability limits, and Clockwork's decision.
