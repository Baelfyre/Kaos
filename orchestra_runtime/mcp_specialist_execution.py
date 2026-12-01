from __future__ import annotations

# @codebase_provenance_JEO
# @codebase_rights_JEO

from collections.abc import Callable
from pathlib import Path
from typing import TextIO
from uuid import uuid4

from .application.ports.specialist_execution import ReadOnlyWorkspaceProvider
from .factories import AdapterFactory
from .interfaces import IIDEAdapter, IReadOnlySpecialistExecutionEngine, ISpecialistExecutionEngine
from .mcp_transport import McpToolTransport, RuntimeFactory
from .repositories import ManifestRepository, SkillSourceRepository
from .services import (
    ContextAssembler,
    GovernanceValidator,
    InMemoryAuditSink,
    RouterService,
    SkillRegistry,
    build_compatibility_composition,
)
from .specialist_execution import SpecialistExecutionMode, SpecialistRuntimeExecutor


SpecialistExecutionEngineFactory = Callable[[], ISpecialistExecutionEngine | IReadOnlySpecialistExecutionEngine]


class _RestrictedCommandAdapter(IIDEAdapter):
    """Expose only commands from a trusted startup-time specialist-command map."""

    def __init__(self, backing: IIDEAdapter, commands: frozenset[str]) -> None:
        self._backing = backing
        self._commands = commands

    @property
    def adapter_name(self) -> str:
        return self._backing.adapter_name

    def provide_context(self, prompt: str, metadata: dict | None = None):
        return self._backing.provide_context(prompt, metadata)

    def expose_commands(self) -> tuple[str, ...]:
        return tuple(command for command in self._backing.expose_commands() if command in self._commands)

    def parse_command(self, prompt: str, metadata: dict | None = None):
        return self._backing.parse_command(prompt, metadata)


def _normalize_specialist_command_pairs(
    pairs: tuple[tuple[str, str], ...] | None,
) -> tuple[tuple[str, str], ...] | None:
    if pairs is None:
        return None
    normalized: list[tuple[str, str]] = []
    for pair in pairs:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("allowed specialist-command entries must be exact two-item pairs")
        specialist, command = pair
        if not isinstance(specialist, str) or not isinstance(command, str):
            raise ValueError("allowed specialist-command pair values must be strings")
        if specialist != specialist.strip() or command != command.strip():
            raise ValueError("allowed specialist-command pair values must not include surrounding whitespace")
        if any(character in specialist or character in command for character in ("\r", "\n", "\x00")):
            raise ValueError("allowed specialist-command pair values contain an unsafe control character")
        item = (specialist.strip().casefold(), command.strip().casefold())
        if not all(item):
            raise ValueError("allowed specialist-command pair values must be non-empty")
        normalized.append(item)
    if not normalized or len(set(normalized)) != len(normalized):
        raise ValueError("allowed specialist-command pairs must be non-empty and unique")
    return tuple(normalized)


def build_mcp_specialist_runtime_factory(
    repo_root: Path | str,
    *,
    execution_engine_factory: SpecialistExecutionEngineFactory,
    execution_mode: SpecialistExecutionMode = SpecialistExecutionMode.DETERMINISTIC_TEST_ENGINE,
    backing_adapter: str = "codex",
    read_only_workspace_provider: ReadOnlyWorkspaceProvider | None = None,
    allowed_specialist_command_pairs: tuple[tuple[str, str], ...] | None = None,
) -> RuntimeFactory:
    """Build an MCP runtime that explicitly opts into a specialist execution engine.

    The existing build_mcp_runtime_factory remains route-only. Engine selection is
    constructor-owned and cannot be supplied through MCP client metadata or tool input.
    """

    root = Path(repo_root).resolve()
    adapter_name = str(backing_adapter).strip().casefold()
    if not adapter_name:
        raise ValueError("backing_adapter must be non-empty")
    if not callable(execution_engine_factory):
        raise TypeError("execution_engine_factory must be callable")
    mode = SpecialistExecutionMode(execution_mode)
    allowed_pairs = _normalize_specialist_command_pairs(allowed_specialist_command_pairs)
    if mode is SpecialistExecutionMode.HOST_NATIVE and allowed_pairs is None:
        raise ValueError("HOST_NATIVE MCP execution requires an exact specialist-command allowlist")

    def factory() -> tuple[SpecialistRuntimeExecutor, IIDEAdapter]:
        manifest_repository = ManifestRepository(root)
        skill_repository = SkillSourceRepository(root)
        skill_registry = SkillRegistry(manifest_repository, skill_repository)
        audit_sink = InMemoryAuditSink()
        composition = build_compatibility_composition(
            skill_registry,
            audit_sink,
            run_id=f"mcp-{uuid4().hex}",
        )
        allowed_commands: frozenset[str] | None = None
        if allowed_pairs is not None:
            command_to_specialist: dict[str, str] = {}
            for binding in composition.policy.bindings:
                existing_specialist = command_to_specialist.get(binding.command_name)
                if existing_specialist is not None and existing_specialist != binding.skill_slug:
                    raise RuntimeError(f"ambiguous runtime binding for command '{binding.command_name}'")
                command_to_specialist[binding.command_name] = binding.skill_slug
            mismatches = tuple(
                pair for pair in allowed_pairs if command_to_specialist.get(pair[1]) != pair[0]
            )
            if mismatches:
                raise ValueError(f"allowed specialist-command pairs do not match runtime policy: {mismatches}")
            allowed_commands = frozenset(command for _, command in allowed_pairs)
        engine = execution_engine_factory()
        if not isinstance(engine, (ISpecialistExecutionEngine, IReadOnlySpecialistExecutionEngine)):
            raise TypeError("execution_engine_factory must return ISpecialistExecutionEngine or IReadOnlySpecialistExecutionEngine")
        executor = SpecialistRuntimeExecutor(
            skill_registry,
            RouterService(skill_registry),
            GovernanceValidator(),
            ContextAssembler(manifest_repository),
            composition,
            execution_engine=engine,
            execution_mode=mode,
            read_only_workspace_provider=read_only_workspace_provider,
        )
        adapter = AdapterFactory.create(adapter_name, root)
        if allowed_commands is not None:
            adapter = _RestrictedCommandAdapter(adapter, allowed_commands)
        return executor, adapter

    return factory


def build_mcp_stdio_transport_with_specialist_execution(
    repo_root: Path | str,
    *,
    execution_engine_factory: SpecialistExecutionEngineFactory,
    execution_mode: SpecialistExecutionMode = SpecialistExecutionMode.DETERMINISTIC_TEST_ENGINE,
    backing_adapter: str = "codex",
    read_only_workspace_provider: ReadOnlyWorkspaceProvider | None = None,
    allowed_specialist_command_pairs: tuple[tuple[str, str], ...] | None = None,
    error_stream: TextIO | None = None,
) -> McpToolTransport:
    """Explicit opt-in MCP transport builder for typed specialist execution."""

    root = Path(repo_root).resolve()
    manifest = ManifestRepository(root).load_manifest()
    server_version = str(manifest.get("version", "")).strip()
    if not server_version:
        raise ValueError("plugin.json must declare a non-empty version")
    return McpToolTransport(
        build_mcp_specialist_runtime_factory(
            root,
            execution_engine_factory=execution_engine_factory,
            execution_mode=execution_mode,
            backing_adapter=backing_adapter,
            read_only_workspace_provider=read_only_workspace_provider,
            allowed_specialist_command_pairs=allowed_specialist_command_pairs,
        ),
        server_name="orchestra",
        server_version=server_version,
        error_stream=error_stream,
    )
