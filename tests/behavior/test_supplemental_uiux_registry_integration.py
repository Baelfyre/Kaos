import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_uiux_reference_command_routes_to_the_pinned_cloak_source():
    plugin = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    routes = json.loads((ROOT / "machine/routing/routes.v1.json").read_text(encoding="utf-8"))
    index = json.loads((ROOT / "README.json").read_text(encoding="utf-8"))
    command = (ROOT / "commands/uiux-reference.md").read_text(encoding="utf-8")
    integration = (ROOT / "docs/project/SUPPLEMENTAL_UI_UX_REGISTRY_INTEGRATION.md").read_text(encoding="utf-8")

    assert "uiux-reference" in plugin["commands"]
    assert routes["command_routes"]["uiux-reference"] == {
        "specialist": "cloak",
        "route_id": "ui-ux-reference",
    }
    direct_route = next(route for route in routes["direct_routes"] if route["route_id"] == "ui-ux-reference")
    assert direct_route["target"] == "cloak"
    assert "exact pinned reference snapshot" in direct_route["condition"]

    registry = index["capabilities"]["supplemental_uiux_reference_registry"]
    assert registry["repository"] == "Baelfyre/Kaos-Supplemental-UI-UX-Registry"
    assert registry["source_commit"] == "870ed16f48fda416a370db24dbe059b011cf291d"
    assert registry["manifest_sha256"] == "7ca7377e8b0a122fb6a0ca15b2132c8b31c0d213ab200e56b9a325be5750925f"
    assert "NEEDS EVIDENCE" in command
    assert "NEEDS EVIDENCE" in integration
    assert "floating" in command and "floating `main` branch" in integration
