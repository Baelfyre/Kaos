from __future__ import annotations

# @codebase_provenance_JEO
# @codebase_rights_JEO

from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat

from internal.codex_app_server_bridge import (
    CODEX_READ_ROOT_ISOLATION_ERROR,
    CODEX_READ_ROOT_ISOLATION_SUPPORTED,
    CodexAppServerConfig,
    CodexAppServerExecutionEngine,
)
from orchestra_runtime.mcp_specialist_execution import build_mcp_stdio_transport_with_specialist_execution
from orchestra_runtime.mcp_transport import McpToolTransport
from orchestra_runtime.specialist_execution import SpecialistExecutionMode


HOST_NATIVE_CONFIG_VERSION = "kaos.host-native-mcp-config.v1"
HOST_NATIVE_SPECIALIST_COMMAND_PAIRS = (("scribe", "review-docs"),)
_CONFIG_FIELDS = {
    "schema_version",
    "host_native_opt_in",
    "model",
    "reasoning_effort",
    "allowed_specialist_command_pairs",
}
_MAX_CONFIG_BYTES = 16 * 1024


@dataclass(frozen=True, slots=True)
class HostNativeMcpConfig:
    model: str
    reasoning_effort: str
    allowed_specialist_command_pairs: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        for name, value in (("model", self.model), ("reasoning_effort", self.reasoning_effort)):
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError(f"{name} must be explicitly configured without surrounding whitespace")
            if any(character in value for character in ("\r", "\n", "\x00")):
                raise ValueError(f"{name} contains an unsafe control character")
        if self.allowed_specialist_command_pairs != HOST_NATIVE_SPECIALIST_COMMAND_PAIRS:
            raise ValueError("this host-native path permits only the scribe/review-docs pair")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate configuration key: {key}")
        result[key] = value
    return result


def load_host_native_mcp_config(config_path: Path | str) -> HostNativeMcpConfig:
    path = Path(config_path)
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(os.path, "isjunction", lambda value: False)(str(path)):
            raise ValueError("host-native config must not be a symbolic link or junction")
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("host-native startup requires an existing regular config file")
        with path.open("rb") as source:
            opened = os.fstat(source.fileno())
            if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != (
                opened.st_dev,
                opened.st_ino,
                opened.st_size,
                opened.st_mtime_ns,
            ):
                raise ValueError("host-native config changed while being opened")
            raw = source.read(_MAX_CONFIG_BYTES + 1)
        if len(raw) > _MAX_CONFIG_BYTES:
            raise ValueError("host-native config file is too large")
        payload = json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"host-native config could not be read as strict JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValueError("host-native config must be a JSON object")
    if set(payload) != _CONFIG_FIELDS:
        raise ValueError("host-native config fields are missing or unknown")
    if payload.get("schema_version") != HOST_NATIVE_CONFIG_VERSION:
        raise ValueError("host-native config schema_version is unsupported")
    if payload.get("host_native_opt_in") is not True:
        raise ValueError("host_native_opt_in must be explicitly true")

    raw_pairs = payload.get("allowed_specialist_command_pairs")
    if not isinstance(raw_pairs, list):
        raise ValueError("allowed_specialist_command_pairs must be an array")
    parsed_pairs: list[tuple[str, str]] = []
    for item in raw_pairs:
        if not isinstance(item, dict) or set(item) != {"specialist", "command"}:
            raise ValueError("each allowlist entry must contain only specialist and command")
        specialist = item.get("specialist")
        command = item.get("command")
        if not isinstance(specialist, str) or not isinstance(command, str):
            raise ValueError("allowlist specialist and command values must be strings")
        parsed_pairs.append((specialist, command))

    return HostNativeMcpConfig(
        model=payload.get("model"),  # type: ignore[arg-type]
        reasoning_effort=payload.get("reasoning_effort"),  # type: ignore[arg-type]
        allowed_specialist_command_pairs=tuple(parsed_pairs),
    )


def build_host_native_mcp_transport(
    repo_root: Path | str,
    config: HostNativeMcpConfig,
) -> McpToolTransport:
    """Construct the explicit opt-in path; the default MCP transport remains route-only."""

    if not isinstance(config, HostNativeMcpConfig):
        raise TypeError("host-native config must come from explicit operator configuration")
    if not CODEX_READ_ROOT_ISOLATION_SUPPORTED:
        raise ValueError(CODEX_READ_ROOT_ISOLATION_ERROR)
    root = Path(repo_root).resolve()
    engine_config = CodexAppServerConfig(
        model=config.model,
        reasoning_effort=config.reasoning_effort,
        require_clean_worktree=True,
        approval_policy="never",
        sandbox_mode="read-only",
        network_access=False,
        allowed_specialist_command_pairs=config.allowed_specialist_command_pairs,
    )
    return build_mcp_stdio_transport_with_specialist_execution(
        root,
        execution_engine_factory=lambda: CodexAppServerExecutionEngine(root, config=engine_config),
        execution_mode=SpecialistExecutionMode.HOST_NATIVE,
        backing_adapter="codex",
        allowed_specialist_command_pairs=config.allowed_specialist_command_pairs,
    )
