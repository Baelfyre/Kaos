from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import queue
import re
import shutil
import stat
import subprocess
import threading
import time
from typing import Any, Callable

from orchestra_runtime.interfaces import ISpecialistExecutionEngine
from orchestra_runtime.specialist_execution import (
    SPECIALIST_EXECUTION_RECEIPT_VERSION,
    SpecialistExecutionMode,
    SpecialistExecutionReceipt,
    SpecialistExecutionRequest,
    SpecialistExecutionStatus,
    SpecialistSideEffectClass,
)


ENGINE_ID = "orchestra.codex-app-server"
ENGINE_VERSION = "1"
_DENIED_ITEM_TYPES = {
    "fileChange",
    "mcpToolCall",
    "dynamicToolCall",
    "collabToolCall",
    "webSearch",
}
_ALLOWED_ITEM_TYPES = {
    "agentMessage",
    "commandExecution",
    "reasoning",
    "userMessage",
    "plan",
    "contextCompaction",
    "enteredReviewMode",
    "exitedReviewMode",
}
_APPROVAL_REQUESTS = {
    "item/commandExecution/requestApproval",
    "item/fileChange/requestApproval",
    "item/permissions/requestApproval",
    "mcpServer/elicitation/request",
}
_OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string", "minLength": 1},
        "findings": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "evidence": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "minLength": 1},
        },
        "non_mutating": {"type": "boolean"},
    },
    "required": ["summary", "findings", "evidence", "non_mutating"],
}
_MAX_IGNORED_SNAPSHOT_FILES = 10_000
_MAX_IGNORED_SNAPSHOT_FILE_BYTES = 16 * 1024 * 1024
_MAX_IGNORED_SNAPSHOT_TOTAL_BYTES = 128 * 1024 * 1024
_MAX_GIT_METADATA_FILE_BYTES = 4 * 1024 * 1024
_MAX_REPOSITORY_SNAPSHOT_DIRECTORIES = 20_000
_MAX_REPOSITORY_SNAPSHOT_ENTRIES = 100_000
_MAX_SPECIALIST_SOURCE_BYTES = 1024 * 1024
_MAX_APP_SERVER_STDERR_BYTES = 16 * 1024
_APP_SERVER_STDERR_READ_BYTES = 4096
_MAX_APP_SERVER_STDOUT_LINE_BYTES = 1024 * 1024
_MAX_APP_SERVER_QUEUED_MESSAGES = 32
_MAX_APP_SERVER_REQUEST_CHARS = 64 * 1024 * 1024
_MAX_HOST_COMMAND_OUTPUT_BYTES = 4 * 1024 * 1024
_MAX_GIT_COMMAND_OUTPUT_BYTES = 64 * 1024 * 1024
_COMMAND_OUTPUT_READ_BYTES = 64 * 1024
_APP_SERVER_SEND_TIMEOUT_SECONDS = 5.0
_MAX_RPC_DIAGNOSTIC_ELAPSED_MS = 60_000
_RPC_WAIT_POLL_SECONDS = 0.05
_CODEX_VERSION_PATTERN = re.compile(
    r"codex-cli [0-9]+\.[0-9]+\.[0-9]+\Z",
    re.ASCII,
)
# Codex CLI 0.172.0's installed App Server schema has no readable-root field
# for a readOnly sandbox. Do not infer isolation from cwd, prompts, or network
# denial; until the host can enforce roots, host-native execution stays blocked.
CODEX_READ_ROOT_ISOLATION_SUPPORTED = False
CODEX_READ_ROOT_ISOLATION_ERROR = (
    "repository-only read isolation is unsupported by Codex CLI 0.172.0; "
    "refusing host-native Scribe execution before App Server start"
)
_CODEX_CHILD_ENV_ALLOWLIST = frozenset(
    {
        "appdata",
        "codex_home",
        "comspec",
        "homedrive",
        "homepath",
        "home",
        "lang",
        "lc_all",
        "lc_ctype",
        "localappdata",
        "logname",
        "no_color",
        "pathext",
        "path",
        "programdata",
        "systemroot",
        "temp",
        "term",
        "tmp",
        "user",
        "username",
        "userprofile",
        "windir",
        "xdg_config_home",
    }
)


class CodexAppServerError(RuntimeError):
    pass


class CodexAppServerRpcError(CodexAppServerError):
    """Sanitized failure returned by an App Server JSON-RPC request."""


class CodexAppServerRpcTimeout(TimeoutError):
    """An App Server JSON-RPC request exceeded its bounded deadline."""


def _rpc_diagnostic(
    method: str,
    category: str,
    *,
    started_at: float,
    exit_status: int | None,
    rpc_code: int | float | None = None,
) -> str:
    safe_method = (
        method
        if isinstance(method, str)
        and 0 < len(method) <= 80
        and all(
            character.isascii() and (character.isalnum() or character in "._/-")
            for character in method
        )
        else "unknown"
    )
    safe_categories = {
        "child_exit",
        "child_eof",
        "malformed_response",
        "resource_limit",
        "rpc_rejected",
        "rpc_timeout",
        "transport_error",
    }
    safe_category = category if category in safe_categories else "transport_error"
    elapsed_ms = min(
        _MAX_RPC_DIAGNOSTIC_ELAPSED_MS,
        max(0, int((time.monotonic() - started_at) * 1000)),
    )
    parts = [
        "Codex App Server RPC diagnostic:",
        f"method={safe_method}",
        f"category={safe_category}",
        f"elapsed_ms={elapsed_ms}",
        f"exit_status={exit_status if isinstance(exit_status, int) else 'unknown'}",
    ]
    if isinstance(rpc_code, (int, float)) and not isinstance(rpc_code, bool):
        parts.append(f"rpc_code={rpc_code}")
    return " ".join(parts)


@dataclass(slots=True)
class _RepositoryEffectEvidence:
    side_effect_class: SpecialistSideEffectClass = SpecialistSideEffectClass.UNKNOWN
    changed_paths: tuple[str, ...] = ()
    verification_state: str = "UNKNOWN"
    observed_changes: bool = False
    verification_error: str | None = None
    cleanup_error: str | None = None

    def mark_no_process_started(self) -> None:
        self.side_effect_class = SpecialistSideEffectClass.NONE
        self.changed_paths = ()
        self.verification_state = "NOT_STARTED"

    def mark_pre_execution_snapshot(self) -> None:
        self.side_effect_class = SpecialistSideEffectClass.NONE
        self.changed_paths = ()
        self.verification_state = "PRE_EXECUTION"

    def mark_execution_may_have_started(self) -> None:
        self.side_effect_class = SpecialistSideEffectClass.UNKNOWN
        self.changed_paths = ()
        self.verification_state = "UNKNOWN"

    def record_after_snapshot(
        self,
        before: tuple[str, str, str, str, str, str],
        after: object,
    ) -> bool:
        if (
            not isinstance(after, tuple)
            or len(after) != 6
            or not all(isinstance(value, str) for value in after)
        ):
            self.mark_unverified("post-execution repository snapshot was malformed")
            return False
        if after == before:
            self.side_effect_class = SpecialistSideEffectClass.READ_ONLY
            self.changed_paths = ()
            self.verification_state = "UNCHANGED"
            return True

        self.observed_changes = True
        status_paths = _changed_paths_from_status(after[2])
        ignored_paths = _changed_paths_from_inventory(before[3], after[3])
        metadata_paths = _changed_paths_from_inventory(
            before[4], after[4], path_prefix="git-metadata"
        )
        directory_paths = _changed_paths_from_inventory(before[5], after[5])
        changed_paths = (
            None
            if any(
                paths is None
                for paths in (status_paths, ignored_paths, metadata_paths, directory_paths)
            )
            else tuple(
                sorted(
                    set(status_paths or ())
                    | set(ignored_paths or ())
                    | set(metadata_paths or ())
                    | set(directory_paths or ())
                )
            )
        )
        if changed_paths:
            self.side_effect_class = SpecialistSideEffectClass.FILE_MUTATION
            self.changed_paths = changed_paths
            self.verification_state = "CHANGES_OBSERVED"
            return False

        self.side_effect_class = SpecialistSideEffectClass.UNKNOWN
        self.changed_paths = ()
        self.verification_state = "UNKNOWN"
        if changed_paths is None:
            self.verification_error = "repository state changed but changed paths were unavailable"
        else:
            self.verification_error = "repository state changed outside the reported file inventory"
        return False

    def mark_unverified(self, reason: str) -> None:
        self.side_effect_class = SpecialistSideEffectClass.UNKNOWN
        self.verification_state = "UNKNOWN"
        self.verification_error = _append_detail(self.verification_error, reason)

    def reason_code(self, base_reason_code: str) -> str:
        if self.verification_state == "UNKNOWN":
            suffix = (
                "REPOSITORY_CHANGES_OBSERVED_EFFECTS_UNVERIFIED"
                if self.observed_changes
                else "EFFECTS_UNVERIFIED"
            )
            return f"{base_reason_code}_{suffix}"
        if self.observed_changes:
            return f"{base_reason_code}_REPOSITORY_CHANGES_OBSERVED"
        return base_reason_code

    def evidence_refs(self) -> tuple[str, ...]:
        if self.verification_state == "NOT_STARTED":
            return ("codex-effects:no-codex-app-server-process-started",)
        if self.verification_state == "PRE_EXECUTION":
            return ("codex-effects:pre-execution-snapshot-no-codex-app-server-process-started",)
        if self.verification_state == "UNCHANGED":
            return (
                "codex-effects:head-tree-status-ignored-files-directories-git-metadata-unchanged",
                "codex-effects:external-host-effects-not-measured",
            )
        if self.verification_state == "UNKNOWN":
            refs = ["codex-effects:unknown"]
            if self.observed_changes:
                refs.append("codex-effects:repository-changes-observed")
            if self.verification_error or self.cleanup_error:
                refs.append("codex-effects:verification-incomplete")
            return tuple(refs)
        if self.verification_state == "CHANGES_OBSERVED":
            return ("codex-effects:repository-changes-observed",)
        return ("codex-effects:unknown",)

    def failure_output(self, output: str) -> str:
        details = [output]
        if self.verification_state == "NOT_STARTED":
            details.append("repository effects: NONE observed; no Codex App Server process started")
        elif self.verification_state == "PRE_EXECUTION":
            details.append(
                "repository effects: NONE observed; pre-execution repository snapshot captured; "
                "no Codex App Server process started"
            )
        elif self.verification_state == "UNCHANGED":
            details.append(
                "recorded repository scope unchanged (HEAD/tree/status, selected Git metadata, "
                "ignored file content/mode, and directory inventory); external host effects were not measured"
            )
        elif self.verification_state == "CHANGES_OBSERVED":
            details.append("repository changes observed")
        else:
            details.append("repository effects: UNKNOWN; verification incomplete")
        if self.changed_paths:
            details.append(f"observed changed paths: {', '.join(self.changed_paths)}")
        if self.verification_error:
            details.append(f"effect verification detail: {self.verification_error}")
        if self.cleanup_error:
            details.append(f"host cleanup detail: {self.cleanup_error}")
        return "; ".join(details)


def _append_detail(current: str | None, detail: str) -> str:
    return f"{current}; {detail}" if current else detail


def _thread_start_reasoning_config(reasoning_effort: str | None) -> dict[str, str] | None:
    if reasoning_effort is None:
        return None
    return {"model_reasoning_effort": reasoning_effort}


def _attest_reasoning_effort(
    reported_effort: object,
    requested_effort: str | None,
    *,
    stage: str,
) -> None:
    if requested_effort is None or reported_effort == requested_effort:
        return
    if stage == "thread/start":
        raise CodexAppServerError(
            "Codex App Server did not confirm the requested reasoning effort"
        )
    if stage == "turn/start":
        raise CodexAppServerError(
            "Codex App Server turn effort did not match the requested effort"
        )
    raise ValueError("reasoning effort attestation stage is unsupported")


@dataclass(frozen=True, slots=True)
class CodexLauncher:
    executable: str
    executable_sha256: str | None
    command_prefix: tuple[str, ...]
    resolution: str


@dataclass(frozen=True, slots=True)
class CodexAppServerConfig:
    model: str = "gpt-5.6-sol"
    reasoning_effort: str | None = None
    turn_timeout_seconds: int = 180
    require_clean_worktree: bool = True
    approval_policy: str = "never"
    sandbox_mode: str = "read-only"
    network_access: bool = False
    allowed_specialist_command_pairs: tuple[tuple[str, str], ...] = (("scribe", "review-docs"),)

    def __post_init__(self) -> None:
        if self.approval_policy != "never":
            raise ValueError("Codex specialist execution requires approval_policy='never'")
        if self.sandbox_mode != "read-only":
            raise ValueError("Codex specialist execution requires sandbox_mode='read-only'")
        if self.network_access is not False:
            raise ValueError("Codex read-only specialist execution cannot enable network access")
        if self.require_clean_worktree is not True:
            raise ValueError("Codex read-only specialist execution requires a clean worktree")
        if (
            not isinstance(self.turn_timeout_seconds, int)
            or isinstance(self.turn_timeout_seconds, bool)
            or self.turn_timeout_seconds < 10
        ):
            raise ValueError("turn_timeout_seconds must be at least 10")
        if not isinstance(self.model, str) or not self.model or self.model != self.model.strip():
            raise ValueError("model must be non-empty")
        if any(character in self.model for character in ("\r", "\n", "\x00")):
            raise ValueError("model contains an unsafe control character")
        if self.reasoning_effort is not None:
            if (
                not isinstance(self.reasoning_effort, str)
                or not self.reasoning_effort
                or self.reasoning_effort != self.reasoning_effort.strip()
            ):
                raise ValueError("reasoning_effort must be non-empty and exact when supplied")
            if any(character in self.reasoning_effort for character in ("\r", "\n", "\x00")):
                raise ValueError("reasoning_effort contains an unsafe control character")

        if not isinstance(self.allowed_specialist_command_pairs, (tuple, list)):
            raise ValueError("allowed specialist-command pairs must be a sequence")
        pairs: list[tuple[str, str]] = []
        for pair in self.allowed_specialist_command_pairs:
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise ValueError("allowed specialist-command entries must be exact two-item pairs")
            specialist, command = pair
            if not isinstance(specialist, str) or not isinstance(command, str):
                raise ValueError("allowed specialist-command pair values must be strings")
            if not specialist or not command or specialist != specialist.strip() or command != command.strip():
                raise ValueError("allowed specialist-command pair values must be exact non-empty names")
            if any(character in specialist or character in command for character in ("\r", "\n", "\x00")):
                raise ValueError("allowed specialist-command pair values contain an unsafe control character")
            pairs.append((specialist.casefold(), command.casefold()))
        if not pairs or len(set(pairs)) != len(pairs):
            raise ValueError("allowed specialist-command pairs must be non-empty and unique")
        object.__setattr__(self, "allowed_specialist_command_pairs", tuple(pairs))


def _sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _codex_child_environment() -> dict[str, str]:
    """Pass only non-secret host/runtime settings needed to launch Codex."""
    return {
        name.upper(): value
        for name, value in os.environ.items()
        if name.casefold() in _CODEX_CHILD_ENV_ALLOWLIST
    }


def _validated_codex_version(output: str) -> str:
    if not isinstance(output, str):
        raise CodexAppServerError("Codex CLI version output is malformed; refusing host execution")
    version = output.strip()
    if len(version) > 128 or not _CODEX_VERSION_PATTERN.fullmatch(version):
        raise CodexAppServerError("Codex CLI version output is malformed; refusing host execution")
    return version


def _bounded_json_size(value: Any, *, limit: int) -> int:
    active_containers: set[int] = set()

    def estimate(item: Any, depth: int) -> int:
        if depth > 64:
            raise OverflowError("Codex App Server request exceeds the configured size limit")
        if item is None or isinstance(item, bool):
            return 5
        if isinstance(item, str):
            size = 2
            for character in item:
                codepoint = ord(character)
                if codepoint > 0xFFFF:
                    size += 12
                elif codepoint > 0x7F or codepoint < 0x20:
                    size += 6
                elif character in '\\"':
                    size += 2
                else:
                    size += 1
                if size > limit:
                    raise OverflowError("Codex App Server request exceeds the configured size limit")
            return size
        if isinstance(item, int):
            decimal_digits = int(item.bit_length() * 0.30103) + 1
            return min(limit + 1, decimal_digits + (1 if item < 0 else 0))
        if isinstance(item, float):
            return min(limit + 1, len(repr(item)) + 1)
        if isinstance(item, (dict, list, tuple)):
            identity = id(item)
            if identity in active_containers:
                raise ValueError("Codex App Server request contains a cycle")
            active_containers.add(identity)
            try:
                if isinstance(item, dict):
                    size = 2 + max(0, len(item) - 1)
                    for key, child in item.items():
                        if not isinstance(key, str):
                            raise TypeError("Codex App Server request keys must be strings")
                        size += estimate(key, depth + 1) + 1 + estimate(child, depth + 1)
                        if size > limit:
                            raise OverflowError("Codex App Server request exceeds the configured size limit")
                    return size
                size = 2 + max(0, len(item) - 1)
                for child in item:
                    size += estimate(child, depth + 1)
                    if size > limit:
                        raise OverflowError("Codex App Server request exceeds the configured size limit")
                return size
            finally:
                active_containers.remove(identity)
        raise TypeError("Codex App Server request contains a non-JSON value")

    estimated_size = estimate(value, 0)
    if estimated_size > limit:
        raise OverflowError("Codex App Server request exceeds the configured size limit")
    return estimated_size


def _run_bounded_stdout_process(
    args: list[str],
    *,
    cwd: Path | None,
    timeout: float,
    env: dict[str, str],
    max_output_bytes: int,
) -> tuple[bytes, int]:
    try:
        process = subprocess.Popen(
            args,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            shell=False,
            env=env,
        )
    except OSError:
        raise CodexAppServerError("host command could not be started") from None

    output = bytearray()
    output_exceeded = threading.Event()
    reader_interrupted = threading.Event()
    reader_errors: list[Exception] = []

    def drain_stdout() -> None:
        assert process.stdout is not None
        stream = getattr(process.stdout, "buffer", process.stdout)
        read_chunk = getattr(stream, "read1", stream.read)
        try:
            while True:
                chunk = read_chunk(_COMMAND_OUTPUT_READ_BYTES)
                if not chunk:
                    return
                available = max_output_bytes - len(output)
                if available > 0:
                    output.extend(chunk[:available])
                if len(chunk) > max(0, available):
                    output_exceeded.set()
        except Exception as exc:
            reader_errors.append(exc)

    reader = threading.Thread(target=drain_stdout, daemon=True)
    reader.start()
    deadline = time.monotonic() + max(0, timeout)
    timed_out = False
    while process.poll() is None:
        if output_exceeded.is_set():
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            break
        output_exceeded.wait(min(remaining, 0.01))

    if process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1)
    else:
        process.wait()

    reader.join(timeout=1)
    if reader.is_alive() and process.stdout is not None:
        reader_interrupted.set()
        try:
            process.stdout.close()
        except (OSError, ValueError):
            pass
        reader.join(timeout=0.25)

    if output_exceeded.is_set():
        raise CodexAppServerError("host command output exceeded the configured size limit")
    if timed_out:
        raise TimeoutError("host command exceeded its bounded deadline")
    if reader_errors or reader_interrupted.is_set():
        raise CodexAppServerError("host command output capture was incomplete") from None
    if reader.is_alive():
        raise CodexAppServerError("host command output reader did not stop")
    return bytes(output), process.returncode or 0


def _run_text(args: list[str], *, cwd: Path | None = None, timeout: int = 30) -> str:
    stdout, returncode = _run_bounded_stdout_process(
        args,
        cwd=cwd,
        timeout=timeout,
        max_output_bytes=_MAX_HOST_COMMAND_OUTPUT_BYTES,
        env=_codex_child_environment(),
    )
    if returncode != 0:
        raise CodexAppServerError(f"host command failed with exit status {returncode}")
    return stdout.decode("utf-8", errors="replace").strip()


_READ_ONLY_HOST_CONFIG_ARGS = (
    "-c",
    'web_search="disabled"',
    "-c",
    'approval_policy="never"',
    "-c",
    'sandbox_mode="read-only"',
    "-c",
    "agents.enabled=false",
)


def _verify_no_effective_mcp_servers(
    command_prefix: tuple[str, ...],
    *,
    cwd: Path,
    command_runner: CommandRunner,
) -> None:
    """Fail closed unless Codex reports an empty effective MCP roster."""
    command = [
        *command_prefix,
        *_READ_ONLY_HOST_CONFIG_ARGS,
        "mcp",
        "list",
        "--json",
    ]
    try:
        output = command_runner(command, cwd=cwd, timeout=20)
    except Exception:
        raise CodexAppServerError(
            "effective Codex MCP server inventory is unavailable; refusing host execution"
        ) from None
    if not isinstance(output, str):
        raise CodexAppServerError(
            "effective Codex MCP server inventory is malformed; refusing host execution"
        )
    try:
        servers = json.loads(output)
    except (TypeError, ValueError):
        raise CodexAppServerError(
            "effective Codex MCP server inventory is malformed; refusing host execution"
        ) from None
    if not isinstance(servers, list):
        raise CodexAppServerError(
            "effective Codex MCP server inventory is malformed; refusing host execution"
        )
    if servers:
        raise CodexAppServerError(
            "effective Codex MCP server inventory is not empty; refusing host execution"
        )


def _run_git_bytes(root: Path, *args: str) -> bytes:
    env = _codex_child_environment()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    stdout, returncode = _run_bounded_stdout_process(
        ["git", "-C", str(root), "-c", "core.fsmonitor=false", *args],
        cwd=root,
        timeout=30,
        env=env,
        max_output_bytes=_MAX_GIT_COMMAND_OUTPUT_BYTES,
    )
    if returncode != 0:
        raise CodexAppServerError(
            f"repository snapshot command failed with exit status {returncode}"
        )
    return stdout


def _run_git_text(root: Path, *args: str) -> str:
    return _run_git_bytes(root, *args).decode("utf-8", errors="strict").strip()


def _parse_git_status_snapshot(raw_status: bytes) -> str:
    records: list[dict[str, str]] = []
    parts = raw_status.split(b"\0")
    index = 0
    while index < len(parts):
        entry = parts[index]
        index += 1
        if not entry:
            continue
        if len(entry) < 4 or entry[2:3] != b" ":
            raise CodexAppServerError("git status returned a malformed repository snapshot")
        status = entry[:2].decode("ascii", errors="strict")
        path = os.fsdecode(entry[3:])
        if not path:
            raise CodexAppServerError("git status returned a pathless repository snapshot entry")
        record = {"status": status, "path": path}
        if "R" in status or "C" in status:
            if index >= len(parts) or not parts[index]:
                raise CodexAppServerError("git status returned an incomplete rename snapshot entry")
            record["previous_path"] = os.fsdecode(parts[index])
            index += 1
        records.append(record)
    records.sort(key=lambda record: (record["path"], record.get("previous_path", ""), record["status"]))
    return json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _git_status_snapshot(root: Path) -> str:
    raw = _run_git_bytes(root, "status", "--porcelain=v1", "--untracked-files=all", "-z")
    return _parse_git_status_snapshot(raw)


def _file_object_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size


def _filesystem_metadata_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        info.st_dev,
        info.st_ino,
        stat.S_IMODE(info.st_mode),
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _filesystem_open_identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    """Identify the same open object without Windows fstat creation-time ambiguity."""
    # On Windows, fstat can report st_ctime_ns as mtime_ns while lstat
    # reports creation time for the same file. Before/after lstat checks
    # retain ctime verification; the opened-handle check must omit it.
    return (
        info.st_dev,
        info.st_ino,
        stat.S_IMODE(info.st_mode),
        info.st_size,
        info.st_mtime_ns,
    )


def _filesystem_metadata_fingerprint(info: os.stat_result) -> str:
    return (
        f"mode:{stat.S_IMODE(info.st_mode):o}:size:{info.st_size}:"
        f"mtime_ns:{info.st_mtime_ns}:ctime_ns:{info.st_ctime_ns}:"
        f"device:{info.st_dev}:inode:{info.st_ino}"
    )


def _read_verified_regular_file(path: Path) -> bytes:
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or stat.S_ISLNK(before.st_mode):
            raise CodexAppServerError("specialist source file is unavailable")
        if before.st_size > _MAX_SPECIALIST_SOURCE_BYTES:
            raise CodexAppServerError("specialist source exceeds the configured size limit")
        with path.open("rb") as source:
            opened = os.fstat(source.fileno())
            if _file_object_identity(before) != _file_object_identity(opened):
                raise CodexAppServerError("specialist source changed while being opened")
            content = source.read(_MAX_SPECIALIST_SOURCE_BYTES + 1)
            after_read = os.fstat(source.fileno())
        after = path.lstat()
    except OSError as exc:
        raise CodexAppServerError("specialist source file is unavailable") from exc
    if (
        len(content) > _MAX_SPECIALIST_SOURCE_BYTES
        or _file_object_identity(before) != _file_object_identity(after_read)
        or _file_object_identity(before) != _file_object_identity(after)
        or len(content) != before.st_size
    ):
        raise CodexAppServerError("specialist source changed while being verified")
    return content


def _ignored_file_path(root: Path, raw_path: str) -> tuple[Path, Path]:
    if not raw_path or "\\" in raw_path:
        raise CodexAppServerError("ignored-file snapshot returned an invalid repository path")
    path_parts = raw_path.split("/")
    if any(part in {"", ".", ".."} or ":" in part for part in path_parts):
        raise CodexAppServerError("ignored-file snapshot returned an unsafe repository path")
    relative = Path(*path_parts)
    if relative.is_absolute():
        raise CodexAppServerError("ignored-file snapshot returned an absolute repository path")

    parent = root
    for part in path_parts[:-1]:
        parent = parent / part
        try:
            info = parent.lstat()
        except OSError as exc:
            raise CodexAppServerError("ignored-file parent path could not be verified") from exc
        is_junction = getattr(os.path, "isjunction", lambda value: False)(str(parent))
        if is_junction or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise CodexAppServerError("ignored-file snapshot cannot traverse a linked or non-directory parent")
    candidate = parent / path_parts[-1]
    try:
        candidate.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        # A final symlink is fingerprinted below without following its target.
        try:
            final_info = candidate.lstat()
        except OSError:
            raise CodexAppServerError("ignored-file path could not be verified") from exc
        if not (stat.S_ISLNK(final_info.st_mode) or getattr(os.path, "isjunction", lambda value: False)(str(candidate))):
            raise CodexAppServerError("ignored-file path escaped the project root") from exc
    return relative, candidate


def _ignored_file_fingerprint(path: Path) -> tuple[str, int]:
    before = path.lstat()
    is_junction = getattr(os.path, "isjunction", lambda value: False)(str(path))
    if is_junction or stat.S_ISLNK(before.st_mode):
        target = os.fsencode(os.readlink(path))
        after = path.lstat()
        if _filesystem_metadata_identity(before) != _filesystem_metadata_identity(after):
            raise CodexAppServerError("ignored link changed while its snapshot was being captured")
        return (
            f"link:{sha256(target).hexdigest()}:{_filesystem_metadata_fingerprint(before)}",
            len(target),
        )
    if not stat.S_ISREG(before.st_mode):
        raise CodexAppServerError("ignored-file snapshot found an unsupported filesystem entry")
    if before.st_size > _MAX_IGNORED_SNAPSHOT_FILE_BYTES:
        raise CodexAppServerError("ignored-file snapshot exceeded its per-file size limit")

    digest = sha256()
    total = 0
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        if _filesystem_open_identity(before) != _filesystem_open_identity(opened):
            raise CodexAppServerError("ignored file changed while its snapshot was being captured")
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            total += len(chunk)
            if total > _MAX_IGNORED_SNAPSHOT_FILE_BYTES:
                raise CodexAppServerError("ignored-file snapshot exceeded its per-file size limit")
            digest.update(chunk)
    after = path.lstat()
    if (
        _filesystem_metadata_identity(before) != _filesystem_metadata_identity(after)
        or total != before.st_size
    ):
        raise CodexAppServerError("ignored file changed while its snapshot was being captured")
    return f"file:{digest.hexdigest()}:{_filesystem_metadata_fingerprint(before)}", total


def _ignored_file_snapshot(root: Path) -> str:
    args = ("ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    raw_paths = _run_git_bytes(root, *args)
    paths = sorted({os.fsdecode(item) for item in raw_paths.split(b"\0") if item})
    if len(paths) > _MAX_IGNORED_SNAPSHOT_FILES:
        raise CodexAppServerError("ignored-file snapshot exceeded its file-count limit")

    entries: list[dict[str, str]] = []
    total_bytes = 0
    for raw_path in paths:
        relative, path = _ignored_file_path(root, raw_path)
        try:
            fingerprint, size = _ignored_file_fingerprint(path)
        except OSError as exc:
            raise CodexAppServerError(f"ignored-file snapshot failed: {type(exc).__name__}: {exc}") from exc
        total_bytes += size
        if total_bytes > _MAX_IGNORED_SNAPSHOT_TOTAL_BYTES:
            raise CodexAppServerError("ignored-file snapshot exceeded its total size limit")
        entries.append({"path": relative.as_posix(), "fingerprint": fingerprint})

    if _run_git_bytes(root, *args) != raw_paths:
        raise CodexAppServerError("ignored-file list changed while its snapshot was being captured")
    return json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _git_metadata_entry_fingerprint(path: Path) -> str:
    try:
        before = path.lstat()
    except FileNotFoundError:
        return "missing"
    is_junction = getattr(os.path, "isjunction", lambda value: False)(str(path))
    if is_junction or stat.S_ISLNK(before.st_mode):
        target = os.fsencode(os.readlink(path))
        after = path.lstat()
        if _filesystem_metadata_identity(before) != _filesystem_metadata_identity(after):
            raise CodexAppServerError("Git metadata link changed while its snapshot was being captured")
        return f"link:{sha256(target).hexdigest()}:{_filesystem_metadata_fingerprint(before)}"
    if stat.S_ISDIR(before.st_mode):
        return f"directory:{_filesystem_metadata_fingerprint(before)}"
    if not stat.S_ISREG(before.st_mode):
        raise CodexAppServerError("Git metadata snapshot found an unsupported filesystem entry")
    if before.st_size > _MAX_GIT_METADATA_FILE_BYTES:
        raise CodexAppServerError("Git metadata snapshot exceeded its per-file size limit")

    digest = sha256()
    total = 0
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        if _filesystem_open_identity(before) != _filesystem_open_identity(opened):
            raise CodexAppServerError("Git metadata changed while its snapshot was being captured")
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            total += len(chunk)
            if total > _MAX_GIT_METADATA_FILE_BYTES:
                raise CodexAppServerError("Git metadata snapshot exceeded its per-file size limit")
            digest.update(chunk)
    after = path.lstat()
    if (
        _filesystem_metadata_identity(before) != _filesystem_metadata_identity(after)
        or total != before.st_size
    ):
        raise CodexAppServerError("Git metadata changed while its snapshot was being captured")
    return f"file:{digest.hexdigest()}:{_filesystem_metadata_fingerprint(before)}"


def _git_metadata_snapshot(root: Path) -> str:
    entries = [
        {"path": ".git", "fingerprint": _git_metadata_entry_fingerprint(root / ".git")}
    ]
    for name in ("config", "config.worktree", "info/exclude"):
        raw_path = _run_git_text(root, "rev-parse", "--git-path", name)
        if not raw_path:
            raise CodexAppServerError("Git metadata path was unavailable")
        path = Path(raw_path)
        if not path.is_absolute():
            path = root / path
        entries.append(
            {"path": name, "fingerprint": _git_metadata_entry_fingerprint(path)}
        )
    return json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _directory_snapshot(root: Path) -> str:
    pending: list[tuple[Path, str]] = [(root, ".")]
    entries: list[dict[str, str]] = []
    scanned_entries = 0
    while pending:
        directory, relative = pending.pop()
        try:
            before = directory.lstat()
            if (
                not stat.S_ISDIR(before.st_mode)
                or stat.S_ISLNK(before.st_mode)
                or getattr(os.path, "isjunction", lambda value: False)(str(directory))
            ):
                raise CodexAppServerError("repository directory snapshot cannot traverse a link")
            with os.scandir(directory) as iterator:
                children = []
                for child in iterator:
                    scanned_entries += 1
                    if scanned_entries > _MAX_REPOSITORY_SNAPSHOT_ENTRIES:
                        raise CodexAppServerError(
                            "repository directory snapshot exceeded its total entry-count limit"
                        )
                    children.append(child)
            children.sort(key=lambda child: child.name)
            after = directory.lstat()
        except OSError as exc:
            raise CodexAppServerError("repository directory snapshot failed") from exc
        if _filesystem_metadata_identity(before) != _filesystem_metadata_identity(after):
            raise CodexAppServerError("repository directories changed while their snapshot was being captured")

        if relative != ".":
            entries.append(
                {"path": relative, "fingerprint": _filesystem_metadata_fingerprint(before)}
            )
        if len(entries) > _MAX_REPOSITORY_SNAPSHOT_DIRECTORIES:
            raise CodexAppServerError("repository directory snapshot exceeded its entry-count limit")

        for child in children:
            if relative == "." and child.name.casefold() == ".git":
                continue
            try:
                is_junction = getattr(os.path, "isjunction", lambda value: False)(child.path)
                if is_junction or child.is_symlink() or not child.is_dir(follow_symlinks=False):
                    continue
            except OSError as exc:
                raise CodexAppServerError("repository directory entry could not be verified") from exc
            child_relative = child.name if relative == "." else f"{relative}/{child.name}"
            pending.append((Path(child.path), child_relative))
            if len(entries) + len(pending) > _MAX_REPOSITORY_SNAPSHOT_DIRECTORIES:
                raise CodexAppServerError("repository directory snapshot exceeded its entry-count limit")

    entries.sort(key=lambda entry: entry["path"])
    return json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _repo_snapshot(root: Path) -> tuple[str, str, str, str, str, str]:
    head_before = _run_git_text(root, "rev-parse", "--verify", "HEAD^{commit}")
    tree_before = _run_git_text(root, "rev-parse", "--verify", "HEAD^{tree}")
    status_before = _git_status_snapshot(root)
    ignored_before = _ignored_file_snapshot(root)
    metadata_before = _git_metadata_snapshot(root)
    directories_before = _directory_snapshot(root)
    status_after = _git_status_snapshot(root)
    ignored_after = _ignored_file_snapshot(root)
    metadata_after = _git_metadata_snapshot(root)
    directories_after = _directory_snapshot(root)
    tree_after = _run_git_text(root, "rev-parse", "--verify", "HEAD^{tree}")
    head_after = _run_git_text(root, "rev-parse", "--verify", "HEAD^{commit}")
    if (head_before, tree_before, status_before, ignored_before, metadata_before, directories_before) != (
        head_after,
        tree_after,
        status_after,
        ignored_after,
        metadata_after,
        directories_after,
    ):
        raise CodexAppServerError("repository state changed while its snapshot was being captured")
    return head_after, tree_after, status_after, ignored_after, metadata_after, directories_after


def _changed_paths_from_status(status: str) -> tuple[str, ...] | None:
    try:
        records = json.loads(status)
    except json.JSONDecodeError:
        return None
    if not isinstance(records, list):
        return None
    paths: list[str] = []
    for record in records:
        if not isinstance(record, dict):
            return None
        status_code = record.get("status")
        path = record.get("path")
        if not isinstance(status_code, str) or len(status_code) != 2 or not isinstance(path, str) or not path:
            return None
        paths.append(path)
        if "R" in status_code or "C" in status_code:
            previous_path = record.get("previous_path")
            if not isinstance(previous_path, str) or not previous_path:
                return None
            paths.append(previous_path)
    return tuple(sorted(set(paths)))


def _changed_paths_from_inventory(
    before: str,
    after: str,
    *,
    path_prefix: str | None = None,
) -> tuple[str, ...] | None:
    try:
        before_entries = json.loads(before)
        after_entries = json.loads(after)
    except json.JSONDecodeError:
        return None

    def by_path(entries: object) -> dict[str, str] | None:
        if not isinstance(entries, list):
            return None
        result: dict[str, str] = {}
        for entry in entries:
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("path"), str)
                or not isinstance(entry.get("fingerprint"), str)
                or entry["path"] in result
            ):
                return None
            result[entry["path"]] = entry["fingerprint"]
        return result

    before_by_path = by_path(before_entries)
    after_by_path = by_path(after_entries)
    if before_by_path is None or after_by_path is None:
        return None
    paths = tuple(
        sorted(
            path
            for path in before_by_path.keys() | after_by_path.keys()
            if before_by_path.get(path) != after_by_path.get(path)
        )
    )
    if path_prefix is None:
        return paths
    return tuple(f"{path_prefix}:{path}" for path in paths)


def discover_codex() -> CodexLauncher:
    candidates: list[Path] = []
    if os.name == "nt":
        try:
            output = _run_text(["where.exe", "codex"], timeout=10)
            candidates.extend(Path(line.strip()) for line in output.splitlines() if line.strip())
        except Exception:
            pass
        for name in ("codex.exe", "codex.cmd", "codex.bat", "codex.ps1"):
            value = shutil.which(name)
            if value:
                candidates.append(Path(value))
    else:
        value = shutil.which("codex")
        if value:
            candidates.append(Path(value))

    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).casefold()
        if key not in seen and candidate.exists():
            seen.add(key)
            unique.append(candidate)
    if not unique:
        raise CodexAppServerError("Codex CLI was not found in PATH")

    preferred = next(
        (item for item in unique if item.suffix.casefold() in {".exe", ".cmd", ".bat"}),
        unique[0],
    )
    suffix = preferred.suffix.casefold()
    if os.name == "nt" and suffix in {".cmd", ".bat"}:
        comspec = os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe")
        prefix = (comspec, "/d", "/s", "/c", str(preferred))
        resolution = "WINDOWS_CMD_WRAPPER"
    elif os.name == "nt" and suffix == ".ps1":
        powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
        if not powershell:
            raise CodexAppServerError("PowerShell is required for the Codex .ps1 launcher")
        prefix = (
            powershell,
            "-NoProfile",
            "-File",
            str(preferred),
        )
        resolution = "POWERSHELL_WRAPPER"
    else:
        prefix = (str(preferred),)
        resolution = "DIRECT_EXECUTABLE"
    return CodexLauncher(
        executable=str(preferred.resolve()),
        executable_sha256=_sha256_file(preferred) if preferred.is_file() else None,
        command_prefix=prefix,
        resolution=resolution,
    )


class _JsonlAppServer:
    def __init__(self, command: list[str], cwd: Path) -> None:
        self.command = command
        self.cwd = cwd
        self.proc: subprocess.Popen[str] | None = None
        self.messages: queue.Queue[dict[str, Any]] = queue.Queue(
            maxsize=_MAX_APP_SERVER_QUEUED_MESSAGES
        )
        self._responses: dict[int, dict[str, Any]] = {}
        self._condition = threading.Condition()
        self._request_id = 0
        self._pending_request_id: int | None = None
        self._reader_error: str | None = None
        self._stdout_eof = False
        self._stderr_tail = bytearray()
        self._stderr_bytes_drained = 0
        self._reader_threads: list[threading.Thread] = []
        self._writer_threads: list[threading.Thread] = []
        self._writer_lock = threading.Lock()
        self._writer_pending = False

    def start(self) -> None:
        self.proc = subprocess.Popen(
            self.command,
            cwd=str(self.cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
            env=_codex_child_environment(),
        )
        self._reader_threads = [
            threading.Thread(target=self._drain_stderr, daemon=True),
            threading.Thread(target=self._read_stdout, daemon=True),
        ]
        for reader in self._reader_threads:
            reader.start()

    def _set_reader_error(self, category: str) -> None:
        with self._condition:
            if self._reader_error is None:
                self._reader_error = category
            self._condition.notify_all()

    def _queue_message(self, message: dict[str, Any]) -> bool:
        try:
            self.messages.put_nowait(message)
        except queue.Full:
            self._set_reader_error("resource_limit")
            return False
        return True

    def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        stream = getattr(self.proc.stderr, "buffer", self.proc.stderr)
        read_chunk = getattr(stream, "read1", stream.read)
        try:
            while True:
                chunk = read_chunk(_APP_SERVER_STDERR_READ_BYTES)
                if not chunk:
                    return
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8", errors="replace")
                self._stderr_bytes_drained = min(
                    2_147_483_647,
                    self._stderr_bytes_drained + len(chunk),
                )
                if len(chunk) >= _MAX_APP_SERVER_STDERR_BYTES:
                    self._stderr_tail[:] = chunk[-_MAX_APP_SERVER_STDERR_BYTES:]
                    continue
                excess = len(self._stderr_tail) + len(chunk) - _MAX_APP_SERVER_STDERR_BYTES
                if excess > 0:
                    del self._stderr_tail[:excess]
                self._stderr_tail.extend(chunk)
        except (OSError, ValueError):
            return

    def _read_stdout(self) -> None:
        assert self.proc and self.proc.stdout
        stream = getattr(self.proc.stdout, "buffer", self.proc.stdout)
        try:
            while True:
                line = stream.readline(_MAX_APP_SERVER_STDOUT_LINE_BYTES + 1)
                if not line:
                    break
                if isinstance(line, str):
                    line = line.encode("utf-8", errors="replace")
                if len(line) > _MAX_APP_SERVER_STDOUT_LINE_BYTES:
                    self._set_reader_error("resource_limit")
                    return
                try:
                    text = line.decode("utf-8", errors="strict").strip()
                except UnicodeError:
                    self._set_reader_error("malformed_response")
                    return
                if not text:
                    continue
                try:
                    message = json.loads(text)
                except (json.JSONDecodeError, UnicodeError):
                    self._set_reader_error("malformed_response")
                    return
                if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                    self._set_reader_error("malformed_response")
                    return

                if "id" not in message:
                    method = message.get("method")
                    params = message.get("params", {})
                    if isinstance(method, str) and method and isinstance(params, (dict, list)):
                        if not self._queue_message(message):
                            return
                        continue
                    else:
                        self._set_reader_error("malformed_response")
                        return

                message_id = message.get("id")
                if not isinstance(message_id, int) or isinstance(message_id, bool):
                    self._set_reader_error("malformed_response")
                    return

                if "method" in message:
                    params = message.get("params", {})
                    if (
                        isinstance(message.get("method"), str)
                        and message.get("method")
                        and isinstance(params, (dict, list))
                    ):
                        if not self._queue_message(message):
                            return
                        continue
                    else:
                        self._set_reader_error("malformed_response")
                        return

                has_result = "result" in message
                has_error = "error" in message
                if has_result == has_error:
                    self._set_reader_error("malformed_response")
                    return
                if has_result and not isinstance(message.get("result"), dict):
                    self._set_reader_error("malformed_response")
                    return
                if has_error:
                    error = message.get("error")
                    code = error.get("code") if isinstance(error, dict) else None
                    error_message = error.get("message") if isinstance(error, dict) else None
                    if (
                        not isinstance(code, (int, float))
                        or isinstance(code, bool)
                        or not isinstance(error_message, str)
                    ):
                        self._set_reader_error("malformed_response")
                        return

                with self._condition:
                    if self._reader_error is not None or message_id != self._pending_request_id:
                        if self._reader_error is None:
                            self._reader_error = "malformed_response"
                    else:
                        self._responses[message_id] = message
                    self._condition.notify_all()
        except (OSError, ValueError):
            self._set_reader_error("transport_error")
        finally:
            with self._condition:
                self._stdout_eof = True
                self._condition.notify_all()
            try:
                self.messages.put_nowait({"_eof": True})
            except queue.Full:
                pass

    def _send(self, payload: dict[str, Any], *, deadline: float) -> None:
        if not self.proc or not self.proc.stdin:
            raise CodexAppServerError("Codex App Server is not running")
        _bounded_json_size(payload, limit=_MAX_APP_SERVER_REQUEST_CHARS)
        serialized = json.dumps(payload, separators=(",", ":")) + "\n"
        if len(serialized) > _MAX_APP_SERVER_REQUEST_CHARS:
            raise OverflowError("Codex App Server request exceeds the configured size limit")
        if time.monotonic() >= deadline:
            raise TimeoutError("Codex App Server request serialization exceeded its deadline")
        result: list[BaseException] = []
        completed = threading.Event()

        def write_request() -> None:
            try:
                assert self.proc and self.proc.stdin
                self.proc.stdin.write(serialized)
                self.proc.stdin.flush()
            except BaseException as exc:
                result.append(exc)
            finally:
                with self._writer_lock:
                    self._writer_pending = False
                completed.set()

        writer = threading.Thread(target=write_request, daemon=True)
        with self._writer_lock:
            self._writer_threads = [
                thread for thread in self._writer_threads if thread.is_alive()
            ]
            if self._writer_pending:
                raise CodexAppServerError("a previous App Server request write is still pending")
            self._writer_pending = True
            self._writer_threads.append(writer)
        try:
            writer.start()
        except BaseException:
            with self._writer_lock:
                self._writer_pending = False
                if writer in self._writer_threads:
                    self._writer_threads.remove(writer)
            raise
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not completed.wait(remaining):
            raise TimeoutError("Codex App Server request write exceeded its deadline")
        with self._writer_lock:
            if writer in self._writer_threads:
                self._writer_threads.remove(writer)
        if result:
            raise result[0]

    def request(self, method: str, params: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        started_at = time.monotonic()
        deadline = started_at + max(0, timeout)
        self._request_id += 1
        request_id = self._request_id
        with self._condition:
            if self._pending_request_id is not None:
                raise CodexAppServerRpcError(
                    _rpc_diagnostic(
                        method,
                        "transport_error",
                        started_at=started_at,
                        exit_status=self.proc.poll() if self.proc else None,
                    )
                )
            self._pending_request_id = request_id
        try:
            try:
                self._send(
                    {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params},
                    deadline=deadline,
                )
            except TimeoutError:
                raise CodexAppServerRpcTimeout(
                    _rpc_diagnostic(
                        method,
                        "rpc_timeout",
                        started_at=started_at,
                        exit_status=self.proc.poll() if self.proc else None,
                    )
                ) from None
            except OverflowError:
                raise CodexAppServerRpcError(
                    _rpc_diagnostic(
                        method,
                        "resource_limit",
                        started_at=started_at,
                        exit_status=self.proc.poll() if self.proc else None,
                    )
                ) from None
            except (BrokenPipeError, CodexAppServerError, OSError, ValueError):
                exit_status = self.proc.poll() if self.proc else None
                category = "child_exit" if exit_status is not None else "transport_error"
                raise CodexAppServerRpcError(
                    _rpc_diagnostic(
                        method,
                        category,
                        started_at=started_at,
                        exit_status=exit_status,
                    )
                ) from None

            process_exit_seen_at: float | None = None
            while True:
                with self._condition:
                    reader_error = self._reader_error
                    message = self._responses.pop(request_id, None)
                    stdout_eof = self._stdout_eof
                if reader_error is not None:
                    diagnostic = _rpc_diagnostic(
                        method,
                        reader_error
                        if reader_error in {"malformed_response", "resource_limit"}
                        else "transport_error",
                        started_at=started_at,
                        exit_status=self.proc.poll() if self.proc else None,
                    )
                    raise CodexAppServerRpcError(diagnostic)
                if message is not None:
                    if "error" in message:
                        rpc_error = message["error"]
                        raise CodexAppServerRpcError(
                            _rpc_diagnostic(
                                method,
                                "rpc_rejected",
                                started_at=started_at,
                                exit_status=self.proc.poll() if self.proc else None,
                                rpc_code=rpc_error.get("code"),
                            )
                        )
                    return message["result"]

                exit_status = self.proc.poll() if self.proc else None
                if stdout_eof:
                    if self.proc is not None and exit_status is None:
                        try:
                            exit_status = self.proc.wait(timeout=0.1)
                        except subprocess.TimeoutExpired:
                            exit_status = self.proc.poll()
                    category = "child_exit" if exit_status is not None else "child_eof"
                    raise CodexAppServerRpcError(
                        _rpc_diagnostic(
                            method,
                            category,
                            started_at=started_at,
                            exit_status=exit_status,
                        )
                    )

                now = time.monotonic()
                if exit_status is not None:
                    if process_exit_seen_at is None:
                        process_exit_seen_at = now
                    elif now - process_exit_seen_at >= _RPC_WAIT_POLL_SECONDS * 2:
                        raise CodexAppServerRpcError(
                            _rpc_diagnostic(
                                method,
                                "child_exit",
                                started_at=started_at,
                                exit_status=exit_status,
                            )
                        )
                remaining = deadline - now
                if remaining <= 0:
                    raise CodexAppServerRpcTimeout(
                        _rpc_diagnostic(
                            method,
                            "rpc_timeout",
                            started_at=started_at,
                            exit_status=exit_status,
                        )
                    )
                wait_seconds = min(remaining, _RPC_WAIT_POLL_SECONDS)
                if process_exit_seen_at is not None:
                    wait_seconds = min(
                        wait_seconds,
                        max(0.001, (_RPC_WAIT_POLL_SECONDS * 2) - (now - process_exit_seen_at)),
                    )
                with self._condition:
                    self._condition.wait(wait_seconds)
        finally:
            with self._condition:
                if self._pending_request_id == request_id:
                    self._pending_request_id = None
                self._responses.pop(request_id, None)

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send(
            {"jsonrpc": "2.0", "method": method, "params": params},
            deadline=time.monotonic() + _APP_SERVER_SEND_TIMEOUT_SECONDS,
        )

    def respond(self, request_id: int, result: dict[str, Any]) -> None:
        self._send(
            {"jsonrpc": "2.0", "id": request_id, "result": result},
            deadline=time.monotonic() + _APP_SERVER_SEND_TIMEOUT_SECONDS,
        )

    def next_message(self, *, timeout: float) -> dict[str, Any] | None:
        with self._condition:
            reader_error = self._reader_error
        if reader_error is not None:
            return {"_protocol_error": reader_error}
        try:
            message = self.messages.get(timeout=timeout)
        except queue.Empty:
            with self._condition:
                reader_error = self._reader_error
                stdout_eof = self._stdout_eof
            if reader_error is not None:
                return {"_protocol_error": reader_error}
            if stdout_eof:
                return {"_eof": True}
            return None
        with self._condition:
            reader_error = self._reader_error
        if reader_error is not None:
            return {"_protocol_error": reader_error}
        return message

    def stop(self) -> None:
        if not self.proc:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass
        for reader in self._reader_threads:
            reader.join(timeout=0.25)
        with self._writer_lock:
            writers = tuple(self._writer_threads)
        for writer in writers:
            writer.join(timeout=0.25)


ClientFactory = Callable[[list[str], Path], Any]
LauncherFactory = Callable[[], CodexLauncher]
SnapshotFactory = Callable[[Path], tuple[str, str, str, str, str, str]]
CommandRunner = Callable[..., str]


class CodexAppServerExecutionEngine(ISpecialistExecutionEngine):
    """Bounded read-only Codex host bridge for E5 specialist execution."""

    def __init__(
        self,
        repo_root: Path | str,
        *,
        config: CodexAppServerConfig | None = None,
        client_factory: ClientFactory = _JsonlAppServer,
        launcher_factory: LauncherFactory = discover_codex,
        snapshot_factory: SnapshotFactory = _repo_snapshot,
        command_runner: CommandRunner = _run_text,
    ) -> None:
        self._root = Path(repo_root).resolve()
        self._config = config or CodexAppServerConfig()
        self._client_factory = client_factory
        self._launcher_factory = launcher_factory
        self._snapshot_factory = snapshot_factory
        self._command_runner = command_runner
        self._last_request: SpecialistExecutionRequest | None = None
        self._last_receipt: SpecialistExecutionReceipt | None = None
        self._last_host_command: tuple[str, ...] = ()
        self._last_host_version: str | None = None

    @property
    def last_request(self) -> SpecialistExecutionRequest | None:
        return self._last_request

    @property
    def last_receipt(self) -> SpecialistExecutionReceipt | None:
        return self._last_receipt

    @property
    def last_host_command(self) -> tuple[str, ...]:
        return self._last_host_command

    @property
    def last_host_version(self) -> str | None:
        return self._last_host_version

    @property
    def engine_id(self) -> str:
        return ENGINE_ID

    @property
    def engine_version(self) -> str:
        return ENGINE_VERSION

    def _receipt(
        self,
        request: SpecialistExecutionRequest,
        *,
        status: SpecialistExecutionStatus,
        reason_code: str,
        output: str,
        host_execution_id: str,
        evidence_refs: tuple[str, ...] = (),
        host_identity: str | None = None,
        side_effect_class: SpecialistSideEffectClass | None = None,
        changed_paths: tuple[str, ...] = (),
    ) -> SpecialistExecutionReceipt:
        return SpecialistExecutionReceipt(
            receipt_version=SPECIALIST_EXECUTION_RECEIPT_VERSION,
            receipt_id=f"codex-receipt.{request.request_digest[:24]}",
            request_id=request.request_id,
            request_digest=request.request_digest,
            run_id=request.run_id,
            adapter_name=request.adapter_name,
            command_name=request.command_name,
            specialist=request.specialist,
            engine_id=self.engine_id,
            engine_version=self.engine_version,
            host_execution_id=host_execution_id,
            status=status,
            reason_code=reason_code,
            output=output,
            evidence_refs=evidence_refs,
            side_effect_class=(
                side_effect_class
                if side_effect_class is not None
                else SpecialistSideEffectClass.READ_ONLY
                if status is SpecialistExecutionStatus.COMPLETED
                else SpecialistSideEffectClass.NONE
            ),
            host_identity=host_identity,
            sandbox_identity="read-only;network=false",
            approval_policy_identity="never",
            changed_paths=changed_paths,
        )

    def _failure_receipt(
        self,
        request: SpecialistExecutionRequest,
        *,
        status: SpecialistExecutionStatus,
        reason_code: str,
        output: str,
        host_execution_id: str,
        effects: _RepositoryEffectEvidence,
    ) -> SpecialistExecutionReceipt:
        return self._receipt(
            request,
            status=status,
            reason_code=effects.reason_code(reason_code),
            output=effects.failure_output(output),
            host_execution_id=host_execution_id,
            evidence_refs=effects.evidence_refs(),
            side_effect_class=effects.side_effect_class,
            changed_paths=effects.changed_paths,
        )

    def execute(self, request: SpecialistExecutionRequest) -> SpecialistExecutionReceipt:
        self._last_request = request
        self._last_receipt = None
        self._last_host_command = ()
        self._last_host_version = None
        host_execution_id = f"codex-app-server.{request.request_digest[:16]}"
        effects = _RepositoryEffectEvidence()
        effects.mark_no_process_started()
        if not CODEX_READ_ROOT_ISOLATION_SUPPORTED:
            receipt = self._failure_receipt(
                request,
                status=SpecialistExecutionStatus.FAILED,
                reason_code="HOST_READ_SCOPE_UNSUPPORTED",
                output=CODEX_READ_ROOT_ISOLATION_ERROR,
                host_execution_id=host_execution_id,
                effects=effects,
            )
            self._last_receipt = receipt
            return receipt
        try:
            receipt = self._execute(request, host_execution_id=host_execution_id, effects=effects)
        except TimeoutError as exc:
            output = (
                f"Codex host setup timed out before a process started: {exc}"
                if effects.verification_state in {"NOT_STARTED", "PRE_EXECUTION"}
                else f"Codex host execution timed out and was interrupted: {exc}"
            )
            receipt = self._failure_receipt(
                request,
                status=SpecialistExecutionStatus.TIMED_OUT,
                reason_code="HOST_EXECUTION_TIMED_OUT",
                output=output,
                host_execution_id=host_execution_id,
                effects=effects,
            )
        except CodexAppServerError as exc:
            receipt = self._failure_receipt(
                request,
                status=SpecialistExecutionStatus.FAILED,
                reason_code="HOST_EXECUTION_FAILED",
                output=str(exc),
                host_execution_id=host_execution_id,
                effects=effects,
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            receipt = self._failure_receipt(
                request,
                status=SpecialistExecutionStatus.FAILED,
                reason_code="HOST_CONSTRAINT_UNENFORCEABLE",
                output=f"{type(exc).__name__}: {exc}",
                host_execution_id=host_execution_id,
                effects=effects,
            )
        except Exception as exc:
            receipt = self._failure_receipt(
                request,
                status=SpecialistExecutionStatus.FAILED,
                reason_code="HOST_EXECUTION_FAILED",
                output=f"{type(exc).__name__}: {exc}",
                host_execution_id=host_execution_id,
                effects=effects,
            )
        self._last_receipt = receipt
        return receipt

    def _execute(
        self,
        request: SpecialistExecutionRequest,
        *,
        host_execution_id: str,
        effects: _RepositoryEffectEvidence,
    ) -> SpecialistExecutionReceipt:
        before = self._snapshot_factory(self._root)
        if not isinstance(before, tuple) or len(before) != 6 or not all(isinstance(item, str) for item in before):
            raise CodexAppServerError("pre-execution repository snapshot was malformed")
        effects.mark_pre_execution_snapshot()
        if self._config.require_clean_worktree and before[2].strip() not in {"", "[]"}:
            raise CodexAppServerError("worktree must be clean before read-only host execution")

        if request.execution_mode is not SpecialistExecutionMode.HOST_NATIVE:
            raise CodexAppServerError("Codex host bridge requires HOST_NATIVE execution mode")
        requested_pair = (request.specialist.casefold(), request.command_name.casefold())
        if requested_pair not in self._config.allowed_specialist_command_pairs:
            raise CodexAppServerError(
                "specialist-command pair is not allowed by this bridge: "
                f"{request.specialist}/{request.command_name}"
            )
        if Path(request.project_root).resolve() != self._root:
            raise CodexAppServerError("request project root does not match the configured bridge root")

        expected_skill_source_path = f"skills/{request.specialist.casefold()}/SKILL.md"
        if request.skill_source_path != expected_skill_source_path:
            raise CodexAppServerError("specialist source path does not match the configured specialist")

        skill_parts = Path(expected_skill_source_path).parts
        skill_path = self._root.joinpath(*skill_parts)
        try:
            skill_path_parent = self._root
            for part in skill_parts[:-1]:
                skill_path_parent = skill_path_parent / part
                parent_info = skill_path_parent.lstat()
                if stat.S_ISLNK(parent_info.st_mode) or getattr(os.path, "isjunction", lambda value: False)(str(skill_path_parent)):
                    raise CodexAppServerError("specialist source cannot traverse a link")
        except OSError as exc:
            raise CodexAppServerError("specialist source file is unavailable") from exc
        skill_bytes = _read_verified_regular_file(skill_path)
        if sha256(skill_bytes).hexdigest() != request.skill_source_digest:
            raise CodexAppServerError("specialist source digest does not match the request")
        try:
            skill_text = skill_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise CodexAppServerError("specialist source is not valid UTF-8") from exc

        process_may_have_started = False
        primary_error: Exception | None = None
        client: Any | None = None
        version = ""
        thread_id = ""
        turn_id = ""
        try:
            launcher = self._launcher_factory()
            process_may_have_started = True
            effects.mark_execution_may_have_started()
            version = _validated_codex_version(
                self._command_runner(
                    [*launcher.command_prefix, "--version"],
                    cwd=self._root,
                    timeout=20,
                )
            )
            self._last_host_version = version
            _verify_no_effective_mcp_servers(
                launcher.command_prefix,
                cwd=self._root,
                command_runner=self._command_runner,
            )
            command = [
                *launcher.command_prefix,
                *_READ_ONLY_HOST_CONFIG_ARGS,
                "app-server",
                "--listen",
                "stdio://",
            ]
            self._last_host_command = tuple(command)
            client = self._client_factory(command, self._root)
            client.start()
            client.request(
                "initialize",
                {
                    "clientInfo": {
                        "name": "orchestra_specialist_host_bridge",
                        "title": "Orchestra Specialist Host Bridge",
                        "version": ENGINE_VERSION,
                    }
                },
                timeout=20,
            )
            client.notify("initialized", {})
            thread_params: dict[str, Any] = {
                "model": self._config.model,
                "cwd": str(self._root),
                "approvalPolicy": "never",
                "sandbox": "read-only",
                "ephemeral": True,
                "serviceName": "orchestra_specialist_host_bridge",
                "developerInstructions": self._developer_instructions(request, skill_text),
            }
            thread_effort_config = _thread_start_reasoning_config(self._config.reasoning_effort)
            if thread_effort_config is not None:
                thread_params["config"] = thread_effort_config
            thread = client.request("thread/start", thread_params, timeout=30)
            reported_model = thread.get("model")
            if reported_model != self._config.model:
                raise CodexAppServerError(
                    "Codex App Server did not confirm the requested model selection"
                )
            reported_effort = thread.get("reasoningEffort")
            _attest_reasoning_effort(
                reported_effort,
                self._config.reasoning_effort,
                stage="thread/start",
            )
            if thread.get("approvalPolicy") != "never":
                raise CodexAppServerError(
                    "Codex App Server did not confirm the never-approval policy"
                )
            reported_sandbox = thread.get("sandbox")
            if (
                not isinstance(reported_sandbox, dict)
                or reported_sandbox.get("type") != "readOnly"
                or reported_sandbox.get("networkAccess") is not False
            ):
                raise CodexAppServerError(
                    "Codex App Server did not confirm a read-only, network-disabled sandbox"
                )
            thread_obj = thread.get("thread")
            if not isinstance(thread_obj, dict) or not thread_obj.get("id"):
                raise CodexAppServerError("thread/start returned no thread id")
            thread_id = str(thread_obj["id"])

            turn_params: dict[str, Any] = {
                "threadId": thread_id,
                "input": [{"type": "text", "text": request.task_input}],
                "cwd": str(self._root),
                "approvalPolicy": "never",
                "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
                "model": self._config.model,
                "outputSchema": _OUTPUT_SCHEMA,
            }
            if self._config.reasoning_effort:
                turn_params["effort"] = self._config.reasoning_effort
            turn = client.request("turn/start", turn_params, timeout=30)
            turn_obj = turn.get("turn")
            if not isinstance(turn_obj, dict) or not turn_obj.get("id"):
                raise CodexAppServerError("turn/start returned no turn id")
            reported_turn_model = turn_obj.get("model")
            if reported_turn_model is not None and reported_turn_model != self._config.model:
                raise CodexAppServerError("Codex App Server turn model did not match the requested model")
            reported_turn_effort = turn_obj.get("effort", turn_obj.get("reasoningEffort"))
            _attest_reasoning_effort(
                reported_turn_effort,
                self._config.reasoning_effort,
                stage="turn/start",
            )
            turn_id = str(turn_obj["id"])

            output, item_types = self._wait_for_turn(
                client,
                thread_id=thread_id,
                turn_id=turn_id,
            )
        except Exception as exc:
            primary_error = exc
        finally:
            if client is not None:
                try:
                    client.stop()
                except Exception as exc:
                    effects.cleanup_error = f"{type(exc).__name__}: {exc}"
                    if primary_error is None:
                        primary_error = CodexAppServerError("Codex host client cleanup failed")
            if process_may_have_started:
                try:
                    after = self._snapshot_factory(self._root)
                except Exception as exc:
                    effects.mark_unverified(
                        f"post-run repository snapshot failed: {type(exc).__name__}: {exc}"
                    )
                    if primary_error is None:
                        primary_error = CodexAppServerError(
                            "post-execution repository snapshot could not be verified"
                        )
                else:
                    unchanged = effects.record_after_snapshot(before, after)
                    if not unchanged and primary_error is None:
                        if effects.observed_changes:
                            primary_error = CodexAppServerError(
                                "read-only Codex execution changed repository state"
                            )
                        else:
                            primary_error = CodexAppServerError(
                                "post-execution repository snapshot could not be verified"
                            )
                if effects.cleanup_error:
                    effects.mark_unverified("host process cleanup did not complete; final effects are unverified")

        if primary_error is not None:
            raise primary_error

        parsed = json.loads(output)
        required_output_fields = {"summary", "findings", "evidence", "non_mutating"}
        if not isinstance(parsed, dict) or set(parsed) != required_output_fields:
            raise CodexAppServerError("host output did not match the required document-analysis schema")
        summary = parsed.get("summary")
        findings = parsed.get("findings")
        evidence = parsed.get("evidence")
        if (
            not isinstance(summary, str)
            or not summary.strip()
            or not isinstance(findings, list)
            or any(not isinstance(item, str) or not item.strip() for item in findings)
            or not isinstance(evidence, list)
            or not evidence
            or any(not isinstance(item, str) or not item.strip() for item in evidence)
        ):
            raise CodexAppServerError("host output contained incomplete document analysis")
        if parsed.get("non_mutating") is not True:
            raise CodexAppServerError("host output did not affirm the non-mutating boundary")
        normalized = json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        host_execution_id = f"codex-app-server.{thread_id}.{turn_id}"
        return self._receipt(
            request,
            status=SpecialistExecutionStatus.COMPLETED,
            reason_code="CODEX_READ_ONLY_SPECIALIST_COMPLETED",
            output=normalized,
            host_execution_id=host_execution_id,
            evidence_refs=(
                "codex-effects:head-tree-status-ignored-files-directories-git-metadata-unchanged",
                "codex-effects:external-host-effects-not-measured",
                f"codex-model:{self._config.model}",
                *(
                    (f"codex-reasoning-effort:{self._config.reasoning_effort}",)
                    if self._config.reasoning_effort is not None
                    else ()
                ),
                "codex-sandbox:read-only",
                "codex-network:false",
                "codex-approval:never",
                f"codex-item-types:{','.join(sorted(item_types))}",
                f"specialist-source-sha256:{request.skill_source_digest}",
            ),
            host_identity=version,
            side_effect_class=SpecialistSideEffectClass.READ_ONLY,
        )

    def _developer_instructions(
        self,
        request: SpecialistExecutionRequest,
        skill_text: str,
    ) -> str:
        return (
            "You are executing as an explicitly routed Orchestra specialist. "
            "The host does not grant authority. Remain read-only. Do not modify files, "
            "use network access, call MCP tools, delegate to subagents, or request broader permissions. "
            f"Command={request.command_name}; Specialist={request.specialist}; "
            f"Request={request.request_id}. Apply the trusted specialist guidance below.\n\n"
            "----- TRUSTED SPECIALIST GUIDANCE -----\n"
            f"{skill_text}\n"
            "----- END TRUSTED SPECIALIST GUIDANCE -----"
        )

    def _wait_for_turn(
        self,
        client: Any,
        *,
        thread_id: str,
        turn_id: str,
    ) -> tuple[str, set[str]]:
        deadline = time.monotonic() + self._config.turn_timeout_seconds
        agent_text: str | None = None
        item_types: set[str] = set()
        while time.monotonic() < deadline:
            message = client.next_message(timeout=0.5)
            if message is None:
                continue
            if message.get("_eof"):
                raise CodexAppServerError("Codex App Server closed before turn completion")
            if message.get("_protocol_error"):
                raise CodexAppServerError(str(message["_protocol_error"]))

            method = message.get("method")
            params = message.get("params") if isinstance(message.get("params"), dict) else {}
            if method and isinstance(message.get("id"), int):
                if method in _APPROVAL_REQUESTS:
                    client.respond(int(message["id"]), {"decision": "cancel"})
                self._interrupt(client, thread_id=thread_id, turn_id=turn_id)
                raise CodexAppServerError(f"host requested authority escalation: {method}")

            if method in {"item/started", "item/completed"}:
                if not self._matches_event_identity(params, thread_id=thread_id, turn_id=turn_id):
                    continue
                item = params.get("item")
                if not isinstance(item, dict) or not isinstance(item.get("type"), str) or not item["type"]:
                    self._interrupt(client, thread_id=thread_id, turn_id=turn_id)
                    raise CodexAppServerError("host emitted a malformed turn item")
                item_type = item["type"]
                item_types.add(item_type)
                if item_type in _DENIED_ITEM_TYPES:
                    self._interrupt(client, thread_id=thread_id, turn_id=turn_id)
                    raise CodexAppServerError(f"denied host activity observed: {item_type}")
                if item_type not in _ALLOWED_ITEM_TYPES:
                    self._interrupt(client, thread_id=thread_id, turn_id=turn_id)
                    raise CodexAppServerError(f"unrecognized host activity observed: {item_type}")
                if method == "item/completed" and item_type == "agentMessage":
                    text = item.get("text")
                    if isinstance(text, str):
                        agent_text = text

            if method == "turn/diff/updated":
                if not self._matches_event_identity(params, thread_id=thread_id, turn_id=turn_id):
                    continue
                diff = params.get("diff")
                if isinstance(diff, str) and diff.strip():
                    self._interrupt(client, thread_id=thread_id, turn_id=turn_id)
                    raise CodexAppServerError("non-empty diff observed during read-only execution")

            if method == "turn/completed":
                event_thread_id = params.get("threadId")
                if isinstance(event_thread_id, str) and event_thread_id != thread_id:
                    continue
                completed = params.get("turn")
                if not isinstance(completed, dict):
                    raise CodexAppServerError("turn/completed payload was malformed")
                completed_turn_id = completed.get("id")
                if event_thread_id != thread_id or completed_turn_id != turn_id:
                    raise CodexAppServerError("turn/completed did not match the active thread and turn")
                status = str(completed.get("status") or "")
                if status == "completed":
                    if agent_text is None:
                        raise CodexAppServerError("completed turn returned no final agent message")
                    return agent_text, item_types
                if status == "interrupted":
                    raise CodexAppServerError("Codex host execution was interrupted")
                raise CodexAppServerError(f"Codex host execution ended with status: {status or 'unknown'}")

            if method == "model/rerouted":
                if not self._matches_event_identity(params, thread_id=thread_id, turn_id=turn_id):
                    continue
                self._interrupt(client, thread_id=thread_id, turn_id=turn_id)
                raise CodexAppServerError("Codex App Server rerouted the requested model")

        self._interrupt(client, thread_id=thread_id, turn_id=turn_id)
        raise TimeoutError("Codex host execution exceeded the configured timeout")

    @staticmethod
    def _matches_event_identity(
        params: dict[str, Any],
        *,
        thread_id: str,
        turn_id: str,
    ) -> bool:
        event_thread_id = params.get("threadId")
        event_turn_id = params.get("turnId")
        if not isinstance(event_thread_id, str) or not event_thread_id:
            raise CodexAppServerError("host turn event did not include a thread id")
        if event_thread_id != thread_id:
            return False
        if not isinstance(event_turn_id, str) or not event_turn_id:
            raise CodexAppServerError("host turn event did not include a turn id")
        return event_turn_id == turn_id

    @staticmethod
    def _interrupt(client: Any, *, thread_id: str, turn_id: str) -> None:
        try:
            client.request(
                "turn/interrupt",
                {"threadId": thread_id, "turnId": turn_id},
                timeout=10,
            )
        except Exception:
            pass
