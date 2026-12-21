# 3D Asset Engineering Standards

## Status and scope

This guide separates format requirements from project contracts and adaptable practice. It is not a universal 3D compliance code. Apply a formal rule only when the selected format, target, contract, or applicable policy makes it relevant.

| Class | Meaning | Example |
| --- | --- | --- |
| **FORMAT REQUIREMENT** | Normative behavior defined by a named standard or file specification | glTF 2.0 coordinate system, units, and material texture semantics |
| **PROJECT CONTRACT** | Explicit acceptance rule for a named product, device, renderer, or receiving system | Maximum download size for the supported mobile range |
| **ENGINEERING PRACTICE** | Repeatable quality check that should be adapted to the use | Inspect silhouette and surfaces from multiple views |
| **HEURISTIC** | Optional starting point, not a pass/fail rule until adopted by the project | A preferred polygon or texture budget |

Record which class supports each acceptance rule. Never turn an example, rule of thumb, or marketing claim into a required standard without project approval.

## 1. Coordinate, scale, and interchange

- State the authoring and delivery units, axis convention, forward direction, origin/pivot, and applied transforms in the asset handoff.
- For glTF 2.0, export and validate the specified right-handed system, +Y up, +Z forward, and meter units. Test scale and orientation in the actual importing scene.
- For USD, set and check stage-level upAxis and metersPerUnit. Referenced assets with different metrics need explicit correctives in the composing stage.
- For CAD/STEP, state the requested ISO 10303 application protocol/version and verify the receiver's interpretation of units, assembly structure, dimensions, and tolerances.
- Do not assume an interchange file preserves every source application's modifier, procedural, shading, rig, animation, or metadata behavior. Test the features the receiving system needs.
- Keep an editable source file when revision or reproducibility is part of the requirement. Identify any delivery that contains only a flattened export.

## 2. Geometry and topology

- Match geometry to the actual deliverable: static render, real-time viewing, deformation, simulation, CAD, or manufacturing.
- Check silhouette, proportion, scale, orientation, normals, disconnected pieces, intersections, openings, hidden surfaces, and required dimensions.
- Use deformation-friendly loops and test poses when rigging is required. Do not equate automatic remeshing with animation-ready topology.
- Require closed/manifold geometry only when the downstream operation needs it, such as a specified solid/printing workflow. Do not impose one topology rule on every asset.
- Set polygon, object, draw-call, precision, and file-size budgets from the destination and test environment. No universal budget is implied here.

## 3. UVs, materials, and textures

- Identify each texture's role, dimensions, color space, channel packing, and material input. Keep base color, roughness, metallic, normals, and emissive data semantically distinct.
- For glTF metallic-roughness materials, follow the specification: base-color and emissive RGB use sRGB encoding; metallic-roughness and normal-map data use linear encoding; metallic is sampled from blue and roughness from green.
- Inspect UV stretching, overlaps, seams, padding, tangent-space normal orientation, and texture resolution at target viewing distance.
- Keep lighting separate from base color when the asset must respond to destination lighting. Deliberately baked appearance is acceptable when the deliverable is a fixed image or the project contract calls for it.
- Confirm the selected renderer's material and extension support. MaterialX, OpenPBR, and KTX2 are optional pipeline choices, not mandatory dependencies.

## 4. Scene, camera, rigging, and animation

- Give objects and materials stable, useful names when downstream editing or interaction depends on them.
- Set camera framing and lighting to make the intended shape legible. Inspect with a neutral material/light setup before accepting a presentation render.
- For animation, identify clips, units/timing, rest pose, skeleton and morph assumptions, loop behavior, and target import support. Test representative deformation poses in the destination.
- Use USD composition only when layer, reference, variant, or scene assembly behavior is needed and supported by participating tools.

## 5. Runtime, performance, and resilience

- Measure a representative asset on the slowest supported device class and the actual target renderer.
- Establish project-specific budgets for transfer size, decode time, memory, draw calls, frame time, and visible quality where those measures affect acceptance.
- Compress geometry or textures only after checking decoder/extension support and visual impact. Keep an uncompressed or higher-quality authoring source when needed.
- Provide a useful loading, error, and unsupported-device state. Do not leave a blank canvas when the asset cannot load.
- Test resize, repeated mount/unmount, and input behavior in the real application when it is interactive.

## 6. Accessible 3D interaction

For web or app experiences with user controls:

- Provide keyboard-operable controls for the meaningful actions. Do not make orbit dragging, pinch, or a path-based gesture the only way to inspect or operate the scene.
- Provide simple single-pointer alternatives for gesture functions, including accessible zoom, rotate, reset, and selection controls when those actions are offered.
- Give controls programmatic names and visible focus. Keep status, errors, labels, and instructions outside a canvas-only rendering surface.
- Provide a concise text description or equivalent structured content for information conveyed by the 3D scene. Do not require a user to infer essential facts from visual geometry alone.
- Respect reduced-motion preferences and allow users to pause or avoid non-essential motion. Keep motion from obscuring controls or labels.
- Test keyboard, pointer, touch, zoom, and screen-reader alternatives on the target platform. Apply the appropriate WCAG 2.2 criteria to the web content; pointer gestures and dragging movements have distinct requirements.

For a non-interactive render or offline asset, mark these interface checks not applicable rather than implying WCAG certification of the model file.

## 7. Source, package, and validation record

When a reusable asset is handed off, include the relevant items below:

- purpose, asset ID/name, target application/runtime, and exact file list;
- authoring tool and version, source file, export tool/settings, and selected format/extensions;
- units, axis, scale, origin, material/texture assumptions, and animation behavior;
- project-specific geometry, texture, performance, and accessibility acceptance values;
- source/provenance notes and applicable attribution or license fields required by the project;
- target import result, test environment, visual review, measured results, date, and known limits.

A manifest may omit fields that do not apply, but should say why when omission could confuse the receiver. Keep credentials and unrelated personal data out of asset packages.

## Primary references

- [Khronos glTF 2.0 specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)
- [OpenUSD introduction](https://openusd.org/dev/intro.html) and [stage coordinate/unit metadata](https://openusd.org/dev/api/group___usd_geom_linear_units__group.html)
- [MaterialX specification](https://materialx.org/Specification.html)
- [OpenPBR Surface specification](https://academysoftwarefoundation.github.io/OpenPBR/)
- [KTX 2.0 specification](https://registry.khronos.org/KTX/specs/2.0/ktxspec.v2.html)
- [Blender retopology](https://docs.blender.org/manual/en/latest/modeling/meshes/retopology.html), [UV unwrapping](https://docs.blender.org/manual/en/latest/modeling/meshes/uv/unwrapping/introduction.html), and [render baking](https://docs.blender.org/manual/en/latest/render/cycles/baking.html)
- [ISO 10303-21:2016](https://www.iso.org/standard/63141.html), the clear-text exchange format for product data described by the ISO 10303 series
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/), including SC 2.5.1 Pointer Gestures, SC 2.5.7 Dragging Movements, SC 2.1.1 Keyboard, and SC 2.3.3 Animation from Interactions
