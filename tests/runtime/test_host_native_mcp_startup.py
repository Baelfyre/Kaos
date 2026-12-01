from __future__ import annotations

import json
from pathlib import Path

import pytest

from internal import kaos_host_native_mcp as host_native


ROOT = Path(__file__).resolve().parents[2]


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": host_native.HOST_NATIVE_CONFIG_VERSION,
        "host_native_opt_in": True,
        "model": "gpt-6-luna",
        "reasoning_effort": "max",
        "allowed_specialist_command_pairs": [
            {"specialist": "scribe", "command": "review-docs"}
        ],
    }
    payload.update(overrides)
    return payload


def _write_config(path: Path, payload: dict[str, object]) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_host_native_config_requires_explicit_model_effort_and_allowlist(tmp_path: Path) -> None:
    config_path = _write_config(tmp_path / "host-native.json", _payload())

    config = host_native.load_host_native_mcp_config(config_path)

    assert config.model == "gpt-6-luna"
    assert config.reasoning_effort == "max"
    assert config.allowed_specialist_command_pairs == (("scribe", "review-docs"),)


@pytest.mark.parametrize(
    "overrides",
    [
        {"host_native_opt_in": False},
        {"allowed_specialist_command_pairs": [{"specialist": "cloak", "command": "review-ui"}]},
        {"model": " gpt-6-luna"},
        {"reasoning_effort": "max\n"},
        {"extra_authority": True},
    ],
)
def test_host_native_config_rejects_missing_opt_in_or_widening(tmp_path: Path, overrides: dict[str, object]) -> None:
    config_path = _write_config(tmp_path / "host-native.json", _payload(**overrides))

    with pytest.raises(ValueError):
        host_native.load_host_native_mcp_config(config_path)


def test_host_native_config_rejects_duplicate_json_fields(tmp_path: Path) -> None:
    config_path = tmp_path / "host-native.json"
    config_path.write_text(
        '{"schema_version":"kaos.host-native-mcp-config.v1",'
        '"host_native_opt_in":true,"model":"gpt-6-luna",'
        '"reasoning_effort":"max","reasoning_effort":"high",'
        '"allowed_specialist_command_pairs":[{"specialist":"scribe","command":"review-docs"}]}',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate configuration key"):
        host_native.load_host_native_mcp_config(config_path)


def test_host_native_builder_fails_closed_before_transport_or_app_server_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def build_transport(root: Path, **kwargs: object):
        captured["root"] = root
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(host_native, "build_mcp_stdio_transport_with_specialist_execution", build_transport)
    config = host_native.HostNativeMcpConfig(
        model="gpt-6-luna",
        reasoning_effort="max",
        allowed_specialist_command_pairs=(("scribe", "review-docs"),),
    )

    with pytest.raises(ValueError, match="repository-only read isolation is unsupported"):
        host_native.build_host_native_mcp_transport(ROOT, config)

    assert host_native.CODEX_READ_ROOT_ISOLATION_SUPPORTED is False
    assert captured == {}
