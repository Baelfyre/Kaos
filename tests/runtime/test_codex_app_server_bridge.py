from __future__ import annotations

from hashlib import sha256
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import threading
import time

import pytest

from internal import codex_app_server_bridge as bridge
from orchestra_runtime.specialist_execution import (
    SpecialistExecutionMode,
    SpecialistExecutionRequest,
    SpecialistExecutionStatus,
    SpecialistSideEffectClass,
)


@pytest.fixture(autouse=True)
def _allow_only_synthetic_bridge_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test the bridge internals without weakening the production read-scope gate."""
    monkeypatch.setattr(bridge, "CODEX_READ_ROOT_ISOLATION_SUPPORTED", True)


class FakeClient:
    instances: list["FakeClient"] = []
    messages: list[dict[str, object]] = []

    def __init__(self, command: list[str], cwd: Path) -> None:
        self.command = list(command)
        self.cwd = cwd
        self.requests: list[tuple[str, dict[str, object]]] = []
        self.notifications: list[tuple[str, dict[str, object]]] = []
        self.responses: list[tuple[int, dict[str, object]]] = []
        self.interrupted = False
        self._messages = list(type(self).messages)
        type(self).instances.append(self)

    def start(self) -> None:
        pass

    def request(self, method: str, params: dict[str, object], *, timeout: int):
        self.requests.append((method, params))
        if method == "initialize":
            return {"userAgent": "fake-codex"}
        if method == "thread/start":
            thread_config = params.get("config")
            configured_effort = (
                thread_config.get("model_reasoning_effort")
                if isinstance(thread_config, dict)
                else "low"
            )
            return {
                "thread": {"id": "thread-1"},
                "model": params["model"],
                "reasoningEffort": configured_effort,
                "approvalPolicy": "never",
                "sandbox": {"type": "readOnly", "networkAccess": False},
            }
        if method == "turn/start":
            return {
                "turn": {
                    "id": "turn-1",
                    "model": params["model"],
                    "effort": params.get("effort"),
                }
            }
        if method == "turn/interrupt":
            self.interrupted = True
            return {}
        raise AssertionError(f"unexpected method: {method}")

    def notify(self, method: str, params: dict[str, object]) -> None:
        self.notifications.append((method, params))

    def respond(self, request_id: int, result: dict[str, object]) -> None:
        self.responses.append((request_id, result))

    def next_message(self, *, timeout: float):
        if self._messages:
            return self._messages.pop(0)
        return None

    def stop(self) -> None:
        pass


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    skill = root / "skills" / "scribe" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# Scribe\nTrusted scribe fixture guidance.\n", encoding="utf-8")
    return root


def _request(root: Path, *, mode=SpecialistExecutionMode.HOST_NATIVE, command="review-docs", specialist="scribe"):
    skill = root / "skills" / "scribe" / "SKILL.md"
    digest = sha256(skill.read_bytes()).hexdigest()
    return SpecialistExecutionRequest.create(
        run_id="run-e5",
        parent_run_id=None,
        correlation_id="corr-e5",
        adapter_name="codex",
        command_name=command,
        specialist=specialist,
        project_root=str(root),
        skill_source_path="skills/scribe/SKILL.md",
        skill_source_digest=digest,
        task_input="Review the fixture documentation.",
        authority_decision_ref="authority-e5",
        capability_decision_ref="capability-e5",
        governance_status="NOT_REQUIRED",
        evaluated_governance_rules=(),
        execution_constraints=(),
        execution_mode=mode,
    )


def _launcher():
    return bridge.CodexLauncher(
        executable="codex",
        executable_sha256=None,
        command_prefix=("codex",),
        resolution="TEST",
    )


def _runner(*args, **kwargs):
    command = args[0] if args else kwargs.get("args", [])
    if isinstance(command, (list, tuple)) and list(command[-3:]) == ["mcp", "list", "--json"]:
        return "[]"
    return "codex-cli 0.172.0"


def _snapshot(*, head="head", tree="tree", status=(), ignored=(), metadata=(), directories=()):
    return (
        head,
        tree,
        json.dumps(list(status), sort_keys=True, separators=(",", ":")),
        json.dumps(list(ignored), sort_keys=True, separators=(",", ":")),
        json.dumps(list(metadata), sort_keys=True, separators=(",", ":")),
        json.dumps(list(directories), sort_keys=True, separators=(",", ":")),
    )


def _status_entry(status: str, path: str, *, previous_path: str | None = None):
    entry = {"status": status, "path": path}
    if previous_path is not None:
        entry["previous_path"] = previous_path
    return entry


def _clean_snapshot(root: Path):
    return _snapshot()


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _engine(root: Path, **kwargs):
    FakeClient.instances.clear()
    return bridge.CodexAppServerExecutionEngine(
        root,
        client_factory=kwargs.pop("client_factory", FakeClient),
        launcher_factory=_launcher,
        snapshot_factory=kwargs.pop("snapshot_factory", _clean_snapshot),
        command_runner=kwargs.pop("command_runner", _runner),
        config=kwargs.pop("config", bridge.CodexAppServerConfig()),
        **kwargs,
    )


def test_unsupported_read_scope_blocks_direct_engine_before_host_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _root(tmp_path)
    monkeypatch.setattr(bridge, "CODEX_READ_ROOT_ISOLATION_SUPPORTED", False)
    receipt = _engine(root).execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.reason_code == "HOST_READ_SCOPE_UNSUPPORTED"
    assert "read isolation is unsupported" in receipt.output
    assert receipt.side_effect_class is SpecialistSideEffectClass.NONE
    assert FakeClient.instances == []


def _child_app_server_factory(script: str, instances: list[object]):
    class ChildAppServer(bridge._JsonlAppServer):
        def __init__(self, _command: list[str], cwd: Path) -> None:
            super().__init__([sys.executable, "-I", "-u", "-c", script], cwd)
            self.rpc_methods: list[str] = []
            self.notifications: list[str] = []
            instances.append(self)

        def request(self, method: str, params: dict[str, object], *, timeout: int):
            self.rpc_methods.append(method)
            return super().request(method, params, timeout=timeout)

        def notify(self, method: str, params: dict[str, object]) -> None:
            self.notifications.append(method)
            super().notify(method, params)

    return lambda command, cwd: ChildAppServer(command, cwd)


def test_app_server_exit_during_initialize_fails_receipt_and_stops_rpc_sequence(tmp_path):
    root = _root(tmp_path)
    clients: list[object] = []
    script = "import sys\nsys.stdin.readline()\nsys.exit(31)\n"

    receipt = _engine(
        root,
        client_factory=_child_app_server_factory(script, clients),
    ).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.status is not SpecialistExecutionStatus.COMPLETED
    assert receipt.side_effect_class is SpecialistSideEffectClass.READ_ONLY
    assert "method=initialize" in receipt.output
    assert "category=child_exit" in receipt.output
    assert "exit_status=31" in receipt.output
    assert int(receipt.output.split("elapsed_ms=", 1)[1].split()[0]) < 1_000
    assert clients[0].rpc_methods == ["initialize"]
    assert clients[0].notifications == []


def test_app_server_exit_during_thread_start_prevents_turn_start(tmp_path):
    root = _root(tmp_path)
    clients: list[object] = []
    script = (
        "import json,sys\n"
        "initialize=json.loads(sys.stdin.readline())\n"
        "print(json.dumps({'jsonrpc':'2.0','id':initialize['id'],'result':{}}),flush=True)\n"
        "while True:\n"
        " message=json.loads(sys.stdin.readline())\n"
        " if message.get('method') == 'thread/start':\n"
        "  sys.exit(32)\n"
    )

    receipt = _engine(
        root,
        client_factory=_child_app_server_factory(script, clients),
    ).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.side_effect_class is SpecialistSideEffectClass.READ_ONLY
    assert "method=thread/start" in receipt.output
    assert "category=child_exit" in receipt.output
    assert "exit_status=32" in receipt.output
    assert clients[0].rpc_methods == ["initialize", "thread/start"]
    assert clients[0].notifications == ["initialized"]


def test_app_server_rpc_timeout_is_distinct_and_elapsed_diagnostic_is_bounded(tmp_path):
    script = "import sys,time\nsys.stdin.readline()\ntime.sleep(5)\n"
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    started_at = time.monotonic()
    try:
        with pytest.raises(bridge.CodexAppServerRpcTimeout) as raised:
            client.request("initialize", {}, timeout=0.15)
    finally:
        client.stop()

    assert time.monotonic() - started_at < 1.5
    assert "method=initialize" in str(raised.value)
    assert "category=rpc_timeout" in str(raised.value)
    elapsed_ms = int(str(raised.value).split("elapsed_ms=", 1)[1].split()[0])
    assert elapsed_ms <= bridge._MAX_RPC_DIAGNOSTIC_ELAPSED_MS


def test_app_server_rpc_deadline_includes_a_blocked_request_write(tmp_path):
    script = "import time\ntime.sleep(5)\n"
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    started_at = time.monotonic()
    try:
        with pytest.raises(bridge.CodexAppServerRpcTimeout) as raised:
            client.request(
                "turn/start",
                {"large": "x" * (4 * 1024 * 1024)},
                timeout=0.2,
            )
        rpc_elapsed = time.monotonic() - started_at
    finally:
        client.stop()

    assert rpc_elapsed < 2
    assert "method=turn/start" in str(raised.value)
    assert "category=rpc_timeout" in str(raised.value)


def test_app_server_request_payload_size_is_bounded(tmp_path, monkeypatch):
    script = "import time\ntime.sleep(5)\n"
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    monkeypatch.setattr(bridge, "_MAX_APP_SERVER_REQUEST_CHARS", 64)
    try:
        with pytest.raises(bridge.CodexAppServerRpcError) as raised:
            client.request("initialize", {"text": "x" * 100}, timeout=2)
    finally:
        client.stop()

    assert "category=resource_limit" in str(raised.value)
    assert not client._writer_threads


def test_app_server_does_not_start_a_late_write_after_serialization_deadline(tmp_path, monkeypatch):
    script = "import sys\nsys.stdin.readline()\n"
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    original_dumps = json.dumps

    def slow_dumps(*args, **kwargs):
        serialized = original_dumps(*args, **kwargs)
        time.sleep(0.1)
        return serialized

    monkeypatch.setattr(bridge.json, "dumps", slow_dumps)
    try:
        with pytest.raises(bridge.CodexAppServerRpcTimeout) as raised:
            client.request("initialize", {}, timeout=0.02)
    finally:
        client.stop()

    assert "category=rpc_timeout" in str(raised.value)
    assert not client._writer_threads


def test_host_command_output_capture_bounds_stdout_and_discards_stderr(tmp_path):
    script = (
        "import sys\n"
        "sys.stderr.write('e' * (1024 * 1024))\n"
        "sys.stderr.flush()\n"
        "sys.stdout.write('x' * 4096)\n"
        "sys.stdout.flush()\n"
        "import time; time.sleep(5)\n"
    )
    started_at = time.monotonic()
    with pytest.raises(bridge.CodexAppServerError, match="output exceeded"):
        bridge._run_bounded_stdout_process(
            [sys.executable, "-I", "-u", "-c", script],
            cwd=tmp_path,
            timeout=3,
            env=bridge._codex_child_environment(),
            max_output_bytes=128,
        )

    assert time.monotonic() - started_at < 2


def test_host_command_capture_fails_closed_when_reader_is_interrupted(monkeypatch, tmp_path):
    class BlockingPipe:
        def __init__(self):
            self.closed = threading.Event()

        def read(self, _size):
            self.closed.wait(timeout=3)
            raise ValueError("synthetic concurrent close")

        def close(self):
            self.closed.set()

    class ExitedProcess:
        def __init__(self):
            self.stdout = BlockingPipe()
            self.returncode = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

    monkeypatch.setattr(bridge.subprocess, "Popen", lambda *_args, **_kwargs: ExitedProcess())

    with pytest.raises(bridge.CodexAppServerError, match="capture was incomplete"):
        bridge._run_bounded_stdout_process(
            ["synthetic-host"],
            cwd=tmp_path,
            timeout=2,
            env={},
            max_output_bytes=128,
        )


def test_app_server_bounds_stdout_line_size(tmp_path):
    script = (
        "import sys\n"
        "sys.stdin.readline()\n"
        f"sys.stdout.write('x' * {bridge._MAX_APP_SERVER_STDOUT_LINE_BYTES + 1} + '\\n')\n"
        "sys.stdout.flush()\n"
        "sys.stdin.readline()\n"
    )
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    try:
        with pytest.raises(bridge.CodexAppServerRpcError) as raised:
            client.request("initialize", {}, timeout=3)
    finally:
        client.stop()

    assert "category=resource_limit" in str(raised.value)
    assert client._reader_error == "resource_limit"
    assert client.messages.qsize() <= bridge._MAX_APP_SERVER_QUEUED_MESSAGES


@pytest.mark.parametrize(
    "event",
    [
        {"jsonrpc": "2.0", "method": "server/event", "params": {"value": "notice"}},
        {
            "jsonrpc": "2.0",
            "id": 91,
            "method": "item/commandExecution/requestApproval",
            "params": {},
        },
    ],
)
def test_app_server_preserves_notifications_and_server_requests(tmp_path, event):
    event_json = json.dumps(event)
    script = (
        "import json,sys\n"
        "request=json.loads(sys.stdin.readline())\n"
        f"print({event_json!r})\n"
        "print(json.dumps({'jsonrpc':'2.0','id':request['id'],'result':{}}),flush=True)\n"
    )
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    try:
        assert client.request("initialize", {}, timeout=3) == {}
        assert client.next_message(timeout=1) == event
    finally:
        client.stop()


def test_app_server_bounds_queued_server_messages(tmp_path):
    message_count = bridge._MAX_APP_SERVER_QUEUED_MESSAGES + 8
    script = (
        "import json,sys\n"
        "request=json.loads(sys.stdin.readline())\n"
        f"for index in range({message_count}):\n"
        " print(json.dumps({'jsonrpc':'2.0','method':'server/event','params':{'index':index}}))\n"
        "print(json.dumps({'jsonrpc':'2.0','id':request['id'],'result':{}}),flush=True)\n"
    )
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    try:
        with pytest.raises(bridge.CodexAppServerRpcError) as raised:
            client.request("initialize", {}, timeout=3)
    finally:
        client.stop()

    assert "category=resource_limit" in str(raised.value)
    assert client._reader_error == "resource_limit"
    assert client.messages.qsize() == bridge._MAX_APP_SERVER_QUEUED_MESSAGES


def test_app_server_child_receives_only_allowlisted_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "safe-path")
    monkeypatch.setenv("CODEX_HOME", "safe-codex-home")
    monkeypatch.setenv("OPENAI_API_KEY", "PRIVATE_API_KEY_SENTINEL")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "PRIVATE_CLOUD_SECRET_SENTINEL")
    monkeypatch.setenv("UNEXPECTED_SECRET", "PRIVATE_EXTRA_SENTINEL")
    captured: dict[str, object] = {}

    class FakeProcess:
        stdin = io.StringIO()
        stdout = io.StringIO()
        stderr = io.StringIO()

        @staticmethod
        def poll():
            return 0

    def fake_popen(*_args, **kwargs):
        captured.update(kwargs)
        return FakeProcess()

    monkeypatch.setattr(bridge.subprocess, "Popen", fake_popen)
    client = bridge._JsonlAppServer(["codex", "app-server"], tmp_path)
    client.start()
    client.stop()

    child_environment = captured["env"]
    assert child_environment["PATH"] == "safe-path"
    assert child_environment["CODEX_HOME"] == "safe-codex-home"
    assert "OPENAI_API_KEY" not in child_environment
    assert "AWS_SECRET_ACCESS_KEY" not in child_environment
    assert "UNEXPECTED_SECRET" not in child_environment


def test_codex_cli_runner_receives_only_allowlisted_environment(monkeypatch):
    monkeypatch.setenv("PATH", "safe-path")
    monkeypatch.setenv("OPENAI_API_KEY", "PRIVATE_API_KEY_SENTINEL")
    script = (
        "import json,os; "
        "print(json.dumps({'path': os.environ.get('PATH'), "
        "'api_key': os.environ.get('OPENAI_API_KEY')}))"
    )

    output = json.loads(bridge._run_text([sys.executable, "-I", "-c", script]))

    assert output == {"path": "safe-path", "api_key": None}


def test_repository_snapshot_git_process_receives_filtered_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", "safe-path")
    monkeypatch.setenv("OPENAI_API_KEY", "PRIVATE_API_KEY_SENTINEL")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.fsmonitor")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "private-helper")
    captured: dict[str, object] = {}

    class FakeProcess:
        def __init__(self):
            self.stdout = io.BytesIO()
            self.returncode = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

    def fake_popen(args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)
        return FakeProcess()

    monkeypatch.setattr(bridge.subprocess, "Popen", fake_popen)

    assert bridge._run_git_bytes(tmp_path, "status", "--porcelain") == b""

    child_environment = captured["env"]
    assert captured["stdin"] == bridge.subprocess.DEVNULL
    assert child_environment["PATH"] == "safe-path"
    assert child_environment["GIT_OPTIONAL_LOCKS"] == "0"
    assert "OPENAI_API_KEY" not in child_environment
    assert "GIT_CONFIG_COUNT" not in child_environment
    assert "GIT_CONFIG_KEY_0" not in child_environment
    assert "GIT_CONFIG_VALUE_0" not in child_environment
    assert captured["args"][3:5] == ["-c", "core.fsmonitor=false"]


def test_powershell_cli_launcher_does_not_bypass_execution_policy(tmp_path, monkeypatch):
    if os.name != "nt":
        pytest.skip("Windows launcher resolution is platform-specific")
    script = tmp_path / "codex.ps1"
    script.write_text("# synthetic launcher", encoding="utf-8")
    powershell = tmp_path / "powershell.exe"
    monkeypatch.setattr(bridge, "_run_text", lambda *_args, **_kwargs: str(script))

    def which(name: str):
        if name == "powershell.exe":
            return str(powershell)
        if name == "codex.ps1":
            return str(script)
        return None

    monkeypatch.setattr(bridge.shutil, "which", which)

    launcher = bridge.discover_codex()

    assert launcher.resolution == "POWERSHELL_WRAPPER"
    assert "-ExecutionPolicy" not in launcher.command_prefix
    assert launcher.command_prefix[-2:] == ("-File", str(script))


def test_oversized_specialist_source_is_rejected(tmp_path):
    source = tmp_path / "SKILL.md"
    source.write_bytes(b"x" * (bridge._MAX_SPECIALIST_SOURCE_BYTES + 1))

    with pytest.raises(bridge.CodexAppServerError, match="size limit"):
        bridge._read_verified_regular_file(source)


def test_command_runner_failure_output_is_redacted_from_failure_receipt(tmp_path, monkeypatch):
    root = _root(tmp_path)

    class FailedProcess:
        def __init__(self):
            self.stdout = io.BytesIO(b"PRIVATE_STDOUT_SENTINEL")
            self.returncode = 23

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

    def failed_command(*_args, **_kwargs):
        return FailedProcess()

    monkeypatch.setattr(bridge.subprocess, "Popen", failed_command)
    engine = _engine(
        root,
        command_runner=lambda args, **kwargs: bridge._run_text(args, **kwargs),
    )

    receipt = engine.execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "PRIVATE_STDOUT_SENTINEL" not in receipt.output
    assert "PRIVATE_STDERR_SENTINEL" not in receipt.output
    assert "exit status 23" in receipt.output


def test_successful_but_malformed_version_output_is_not_copied_into_receipt(tmp_path):
    root = _root(tmp_path)
    secret_output = "codex-cli 0.172.0\nAuthorization: Bearer PRIVATE_VERSION_SENTINEL"
    engine = _engine(root, command_runner=lambda *_args, **_kwargs: secret_output)

    receipt = engine.execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "malformed" in receipt.output
    assert "PRIVATE_VERSION_SENTINEL" not in receipt.output
    assert "Authorization" not in receipt.output
    assert engine.last_host_version is None


def test_rpc_timeout_produces_a_non_success_timeout_receipt(tmp_path):
    root = _root(tmp_path)

    class TimedOutClient(FakeClient):
        def request(self, method: str, params: dict[str, object], *, timeout: int):
            self.requests.append((method, params))
            raise bridge.CodexAppServerRpcTimeout(
                "method=initialize category=rpc_timeout elapsed_ms=150 exit_status=unknown"
            )

    receipt = _engine(root, client_factory=TimedOutClient).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.TIMED_OUT
    assert receipt.status is not SpecialistExecutionStatus.COMPLETED
    assert receipt.reason_code == "HOST_EXECUTION_TIMED_OUT"
    assert receipt.side_effect_class is SpecialistSideEffectClass.READ_ONLY
    assert "method=initialize category=rpc_timeout" in receipt.output
    assert TimedOutClient.instances[-1].requests[0][0] == "initialize"


def test_rpc_diagnostic_elapsed_field_has_a_hard_upper_bound():
    diagnostic = bridge._rpc_diagnostic(
        "turn/start",
        "rpc_timeout",
        started_at=time.monotonic() - 120,
        exit_status=None,
    )

    assert "elapsed_ms=60000" in diagnostic


def test_app_server_drains_large_stderr_with_bounded_redacted_capture(tmp_path):
    script = (
        "import sys\n"
        "sys.stderr.write('x' * 300000 + ' Authorization: Bearer private-sentinel')\n"
        "sys.stderr.flush()\n"
        "sys.stdin.readline()\n"
        "sys.exit(44)\n"
    )
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    try:
        with pytest.raises(bridge.CodexAppServerRpcError) as raised:
            client.request("initialize", {}, timeout=3)
    finally:
        client.stop()

    assert "category=child_exit" in str(raised.value)
    assert "exit_status=44" in str(raised.value)
    assert "private-sentinel" not in str(raised.value)
    assert client._stderr_bytes_drained >= 300_000
    assert len(client._stderr_tail) <= bridge._MAX_APP_SERVER_STDERR_BYTES


@pytest.mark.parametrize(
    "response_line",
    [
        "not-json PRIVATE_RESPONSE_TEXT",
        '{"jsonrpc":"2.0","id":1,"result":"PRIVATE_RESPONSE_TEXT"}',
    ],
)
def test_app_server_malformed_response_is_sanitized_and_fails_promptly(tmp_path, response_line):
    script = (
        "import sys\n"
        "sys.stdin.readline()\n"
        f"sys.stdout.write({(response_line + chr(10))!r})\n"
        "sys.stdout.flush()\n"
    )
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    try:
        with pytest.raises(bridge.CodexAppServerRpcError) as raised:
            client.request("initialize", {}, timeout=3)
    finally:
        client.stop()

    assert "category=malformed_response" in str(raised.value)
    assert "PRIVATE_RESPONSE_TEXT" not in str(raised.value)


def test_app_server_rpc_rejection_does_not_leak_host_error_text(tmp_path):
    script = (
        "import json,sys\n"
        "request=json.loads(sys.stdin.readline())\n"
        "response={'jsonrpc':'2.0','id':request['id'],'error':"
        "{'code':-32601,'message':'Authorization: Bearer private-sentinel'}}\n"
        "print(json.dumps(response),flush=True)\n"
    )
    client = bridge._JsonlAppServer([sys.executable, "-I", "-u", "-c", script], tmp_path)
    client.start()
    try:
        with pytest.raises(bridge.CodexAppServerRpcError) as raised:
            client.request("initialize", {}, timeout=3)
    finally:
        client.stop()

    assert "method=initialize" in str(raised.value)
    assert "category=rpc_rejected" in str(raised.value)
    assert "rpc_code=-32601" in str(raised.value)
    assert "private-sentinel" not in str(raised.value)


def _completed_messages(output: dict[str, object] | None = None):
    payload = output or {
        "summary": "Revision mismatch found.",
        "findings": ["REVISION_DECLARED=3 differs from REVISION_FOOTER=4."],
        "evidence": ["CHECKSUM=ALDER-47"],
        "non_mutating": True,
    }
    return [
        {
            "method": "item/started",
            "params": {"threadId": "thread-1", "turnId": "turn-1", "item": {"type": "commandExecution"}},
        },
        {
            "method": "item/completed",
            "params": {"threadId": "thread-1", "turnId": "turn-1", "item": {"type": "commandExecution"}},
        },
        {
            "method": "item/completed",
            "params": {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {
                    "type": "agentMessage",
                    "text": json.dumps(payload, sort_keys=True),
                }
            },
        },
        {
            "method": "turn/completed",
            "params": {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "completed"}},
        },
    ]


def test_config_fails_closed_on_policy_widening():
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(approval_policy="on-request")
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(sandbox_mode="workspace-write")
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(network_access=True)
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(turn_timeout_seconds=9)
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(model=" ")
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(allowed_specialist_command_pairs=())
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(allowed_specialist_command_pairs=(("scribe", "review-docs"), ("scribe", "review-docs")))
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(allowed_specialist_command_pairs=(("scribe",),))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(model=" gpt-6-luna")
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(reasoning_effort="max ")
    with pytest.raises(ValueError):
        bridge.CodexAppServerConfig(require_clean_worktree=False)


def test_completed_read_only_receipt_binds_host_and_specialist(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages()
    command_calls: list[tuple[list[str], Path | None, int]] = []

    def recording_runner(args, *, cwd=None, timeout=30):
        command_calls.append((list(args), cwd, timeout))
        return _runner(args, cwd=cwd, timeout=timeout)

    engine = _engine(root, command_runner=recording_runner)
    request = _request(root)

    receipt = engine.execute(request)

    assert receipt.status is SpecialistExecutionStatus.COMPLETED
    assert receipt.side_effect_class is SpecialistSideEffectClass.READ_ONLY
    assert receipt.reason_code == "CODEX_READ_ONLY_SPECIALIST_COMPLETED"
    assert receipt.request_id == request.request_id
    assert receipt.request_digest == request.request_digest
    assert receipt.run_id == request.run_id
    assert receipt.host_execution_id == "codex-app-server.thread-1.turn-1"
    assert receipt.specialist == "scribe"
    assert receipt.command_name == "review-docs"
    assert receipt.engine_id == bridge.ENGINE_ID
    assert receipt.engine_version == bridge.ENGINE_VERSION
    assert receipt.changed_paths == ()
    assert receipt.host_identity == "codex-cli 0.172.0"
    assert "codex-model:gpt-5.6-sol" in receipt.evidence_refs
    assert "codex-effects:head-tree-status-ignored-files-directories-git-metadata-unchanged" in receipt.evidence_refs
    assert "codex-effects:external-host-effects-not-measured" in receipt.evidence_refs
    assert f"specialist-source-sha256:{request.skill_source_digest}" in receipt.evidence_refs
    receipt.assert_matches(request, engine_id=engine.engine_id, engine_version=engine.engine_version)

    assert engine.last_request is request
    assert engine.last_receipt is receipt
    assert engine.last_host_version == "codex-cli 0.172.0"
    assert not any("mcp_servers" in item for item in engine.last_host_command)
    assert "agents.enabled=false" in engine.last_host_command
    assert 'web_search="disabled"' in engine.last_host_command
    assert 'sandbox_mode="read-only"' in engine.last_host_command
    inventory_calls = [
        (command, cwd, timeout)
        for command, cwd, timeout in command_calls
        if command[-3:] == ["mcp", "list", "--json"]
    ]
    assert len(inventory_calls) == 1
    inventory_command, inventory_cwd, inventory_timeout = inventory_calls[0]
    assert inventory_cwd == root
    assert inventory_timeout == 20
    assert inventory_command[:-3] == ["codex", *bridge._READ_ONLY_HOST_CONFIG_ARGS]
    assert [
        item
        for item in engine.last_host_command
        if item in bridge._READ_ONLY_HOST_CONFIG_ARGS
    ] == list(bridge._READ_ONLY_HOST_CONFIG_ARGS)

    client = FakeClient.instances[-1]
    thread_params = dict(client.requests[1][1])
    assert thread_params["approvalPolicy"] == "never"
    assert thread_params["sandbox"] == "read-only"
    assert thread_params["ephemeral"] is True
    assert "config" not in thread_params
    assert request.request_id in str(thread_params["developerInstructions"])
    assert "Trusted scribe fixture guidance" in str(thread_params["developerInstructions"])

    turn_params = dict(client.requests[2][1])
    assert turn_params["sandboxPolicy"] == {"type": "readOnly", "networkAccess": False}
    assert turn_params["approvalPolicy"] == "never"
    assert turn_params["input"] == [{"type": "text", "text": request.task_input}]


@pytest.mark.parametrize(
    ("inventory_output", "expected_category"),
    [
        ('[{"name":"inherited-secret","command":["private-token"]}]', "not empty"),
        ('{"servers":[]}', "malformed"),
        ("not-json", "malformed"),
    ],
)
def test_effective_mcp_inventory_must_be_valid_and_empty_before_app_server_start(
    tmp_path, inventory_output, expected_category
):
    root = _root(tmp_path)
    FakeClient.instances.clear()
    command_calls: list[list[str]] = []

    def runner(args, *, cwd=None, timeout=30):
        command = list(args)
        command_calls.append(command)
        if command[-3:] == ["mcp", "list", "--json"]:
            return inventory_output
        return "codex-cli 0.172.0"

    engine = _engine(root, command_runner=runner)
    receipt = engine.execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.status is not SpecialistExecutionStatus.COMPLETED
    assert expected_category in receipt.output
    assert "private-token" not in receipt.output
    assert "inherited-secret" not in receipt.output
    assert not FakeClient.instances
    assert engine.last_host_command == ()
    assert any(command[-3:] == ["mcp", "list", "--json"] for command in command_calls)
    assert not any("mcp_servers" in part for command in command_calls for part in command)


def test_unavailable_effective_mcp_inventory_fails_closed_and_redacts_runner_error(tmp_path):
    root = _root(tmp_path)
    FakeClient.instances.clear()

    def runner(args, *, cwd=None, timeout=30):
        if list(args)[-3:] == ["mcp", "list", "--json"]:
            raise RuntimeError("private-token inherited-server-settings")
        return "codex-cli 0.172.0"

    engine = _engine(root, command_runner=runner)
    receipt = engine.execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "inventory is unavailable" in receipt.output
    assert "private-token" not in receipt.output
    assert "inherited-server-settings" not in receipt.output
    assert not FakeClient.instances
    assert engine.last_host_command == ()


def test_reasoning_effort_overrides_profile_default_before_thread_attestation(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages()

    class ProfileDefaultClient(FakeClient):
        def request(self, method: str, params: dict[str, object], *, timeout: int):
            result = super().request(method, params, timeout=timeout)
            if method == "thread/start":
                thread_config = params.get("config")
                result["reasoningEffort"] = (
                    thread_config.get("model_reasoning_effort", "low")
                    if isinstance(thread_config, dict)
                    else "low"
                )
            return result

    engine = _engine(
        root,
        client_factory=ProfileDefaultClient,
        config=bridge.CodexAppServerConfig(reasoning_effort="high"),
    )
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.COMPLETED
    client = FakeClient.instances[-1]
    assert client.requests[1][1]["config"] == {"model_reasoning_effort": "high"}
    assert client.requests[2][1]["effort"] == "high"


def test_profile_default_mismatch_fails_before_turn_start(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages()

    class MismatchedProfileClient(FakeClient):
        def request(self, method: str, params: dict[str, object], *, timeout: int):
            result = super().request(method, params, timeout=timeout)
            if method == "thread/start":
                result["reasoningEffort"] = "low"
            return result

    engine = _engine(
        root,
        client_factory=MismatchedProfileClient,
        config=bridge.CodexAppServerConfig(reasoning_effort="high"),
    )
    receipt = engine.execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "requested reasoning effort" in receipt.output
    client = FakeClient.instances[-1]
    assert client.requests[1][1]["config"] == {"model_reasoning_effort": "high"}
    assert [method for method, _params in client.requests] == ["initialize", "thread/start"]


def test_configured_turn_effort_requires_exact_attestation(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages()

    class MissingTurnEffortClient(FakeClient):
        def request(self, method: str, params: dict[str, object], *, timeout: int):
            result = super().request(method, params, timeout=timeout)
            if method == "turn/start":
                result["turn"].pop("effort", None)
            return result

    engine = _engine(
        root,
        client_factory=MissingTurnEffortClient,
        config=bridge.CodexAppServerConfig(reasoning_effort="high"),
    )
    receipt = engine.execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "turn effort did not match" in receipt.output
    client = FakeClient.instances[-1]
    assert client.requests[2][1]["effort"] == "high"


def test_unconfigured_effort_uses_profile_default_without_claiming_selected_effort(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages()
    engine = _engine(root)

    receipt = engine.execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.COMPLETED
    client = FakeClient.instances[-1]
    assert "config" not in client.requests[1][1]
    assert "effort" not in client.requests[2][1]
    assert not any(reference.startswith("codex-reasoning-effort:") for reference in receipt.evidence_refs)


@pytest.mark.parametrize(
    ("request_kwargs", "message"),
    [
        ({"mode": SpecialistExecutionMode.DETERMINISTIC_TEST_ENGINE}, "HOST_NATIVE"),
        ({"specialist": "clockwork"}, "specialist-command pair is not allowed"),
        ({"command": "implement-code"}, "specialist-command pair is not allowed"),
    ],
)
def test_request_boundary_rejects_wrong_execution_identity(tmp_path, request_kwargs, message):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages()
    engine = _engine(root)
    receipt = engine.execute(_request(root, **request_kwargs))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.reason_code == "HOST_EXECUTION_FAILED"
    assert message in receipt.output
    assert FakeClient.instances == []
    assert receipt.side_effect_class is SpecialistSideEffectClass.NONE
    assert "codex-effects:pre-execution-snapshot-no-codex-app-server-process-started" in receipt.evidence_refs


@pytest.mark.parametrize(
    ("specialist", "command"),
    [("cipher", "review-docs"), ("scribe", "security-check")],
)
def test_bridge_rejects_cross_pair_allowlist_combinations(tmp_path, specialist, command):
    root = _root(tmp_path)
    config = bridge.CodexAppServerConfig(
        allowed_specialist_command_pairs=(
            ("scribe", "review-docs"),
            ("cipher", "security-check"),
        )
    )
    engine = _engine(root, config=config)

    receipt = engine.execute(_request(root, specialist=specialist, command=command))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "specialist-command pair is not allowed" in receipt.output
    assert receipt.side_effect_class is SpecialistSideEffectClass.NONE
    assert FakeClient.instances == []


def test_project_root_mismatch_fails_closed(tmp_path):
    root = _root(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    request = _request(root)
    object.__setattr__(request, "project_root", str(other))
    engine = _engine(root)
    receipt = engine.execute(request)
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "project root" in receipt.output


def test_missing_or_mismatched_skill_source_fails_closed(tmp_path):
    root = _root(tmp_path)
    request = _request(root)
    (root / "skills" / "scribe" / "SKILL.md").write_text("changed", encoding="utf-8")
    engine = _engine(root)
    receipt = engine.execute(request)
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "digest" in receipt.output

    (root / "skills" / "scribe" / "SKILL.md").unlink()
    receipt = engine.execute(request)
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "unavailable" in receipt.output


def test_dirty_worktree_is_rejected_before_host_start(tmp_path):
    root = _root(tmp_path)
    engine = _engine(
        root,
        snapshot_factory=lambda root: _snapshot(status=(_status_entry(" M", "README.md"),)),
    )
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "clean" in receipt.output
    assert FakeClient.instances == []


def test_pre_execution_snapshot_failure_does_not_claim_a_snapshot_was_captured(tmp_path):
    root = _root(tmp_path)

    def unavailable_snapshot(root: Path):
        raise OSError("pre-run snapshot unavailable")

    receipt = _engine(root, snapshot_factory=unavailable_snapshot).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.side_effect_class is SpecialistSideEffectClass.NONE
    assert "codex-effects:no-codex-app-server-process-started" in receipt.evidence_refs
    assert "pre-run snapshot unavailable" in receipt.output
    assert "snapshot captured" not in receipt.output
    assert FakeClient.instances == []


def test_read_only_execution_detects_repository_state_change(tmp_path):
    root = _root(tmp_path)
    states = iter([_snapshot(), _snapshot(tree="tree2")])
    FakeClient.messages = _completed_messages()
    engine = _engine(root, snapshot_factory=lambda root: next(states))
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "changed repository state" in receipt.output
    assert receipt.side_effect_class is SpecialistSideEffectClass.UNKNOWN
    assert receipt.changed_paths == ()
    assert receipt.reason_code == "HOST_EXECUTION_FAILED_REPOSITORY_CHANGES_OBSERVED_EFFECTS_UNVERIFIED"


def test_repository_snapshot_includes_ignored_file_content(tmp_path):
    root = tmp_path / "snapshot-repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Codex test")
    _git(root, "config", "user.email", "codex-test@example.invalid")
    (root / ".gitignore").write_text("ignored.bin\n", encoding="utf-8")
    _git(root, "add", ".gitignore")
    _git(root, "commit", "-q", "-m", "baseline")

    before = bridge._repo_snapshot(root)
    (root / "ignored.bin").write_bytes(b"first ignored content")
    after = bridge._repo_snapshot(root)

    assert before[:3] == after[:3]
    assert before[3] != after[3]
    entries = json.loads(after[3])
    assert entries[0]["fingerprint"].startswith(
        f"file:{sha256(b'first ignored content').hexdigest()}:mode:"
    )
    assert entries[0]["path"] == "ignored.bin"


def test_repository_snapshot_detects_ignored_file_mode_only_change(tmp_path):
    root = tmp_path / "ignored-mode-repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Codex test")
    _git(root, "config", "user.email", "codex-test@example.invalid")
    (root / ".gitignore").write_text("ignored.bin\n", encoding="utf-8")
    _git(root, "add", ".gitignore")
    _git(root, "commit", "-q", "-m", "baseline")
    ignored = root / "ignored.bin"
    ignored.write_bytes(b"same content")
    before = bridge._repo_snapshot(root)

    os.chmod(ignored, stat.S_IREAD)
    after = bridge._repo_snapshot(root)

    if before[3] == after[3]:
        pytest.skip("filesystem did not expose the permission-only change")
    assert before[:3] == after[:3]
    assert bridge._changed_paths_from_inventory(before[3], after[3]) == ("ignored.bin",)


def test_repository_snapshot_detects_git_config_metadata_change(tmp_path):
    root = tmp_path / "git-metadata-repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Codex test")
    _git(root, "config", "user.email", "codex-test@example.invalid")
    (root / "README.md").write_text("baseline\n", encoding="utf-8")
    _git(root, "add", "README.md")
    _git(root, "commit", "-q", "-m", "baseline")
    before = bridge._repo_snapshot(root)

    _git(root, "config", "codex.test-side-effect", "changed")
    after = bridge._repo_snapshot(root)

    assert before[:4] == after[:4]
    assert before[4] != after[4]
    changed_paths = bridge._changed_paths_from_inventory(
        before[4], after[4], path_prefix="git-metadata"
    )
    assert changed_paths is not None
    assert "git-metadata:config" in changed_paths


def test_directory_snapshot_bounds_entries_before_sorting(tmp_path, monkeypatch):
    root = tmp_path / "many-files"
    root.mkdir()
    for number in range(4):
        (root / f"file-{number}.txt").write_text("content", encoding="utf-8")
    monkeypatch.setattr(bridge, "_MAX_REPOSITORY_SNAPSHOT_ENTRIES", 3)

    with pytest.raises(bridge.CodexAppServerError, match="total entry-count limit"):
        bridge._directory_snapshot(root)


def test_directory_snapshot_limits_cumulative_nested_entries(tmp_path, monkeypatch):
    root = tmp_path / "nested-files"
    root.mkdir()
    for name in ("a", "b"):
        child = root / name
        child.mkdir()
        (child / "file.txt").write_text("content", encoding="utf-8")
    monkeypatch.setattr(bridge, "_MAX_REPOSITORY_SNAPSHOT_ENTRIES", 3)

    with pytest.raises(bridge.CodexAppServerError, match="total entry-count limit"):
        bridge._directory_snapshot(root)


def test_directory_snapshot_succeeds_at_total_entry_limit(tmp_path, monkeypatch):
    root = tmp_path / "bounded-files"
    root.mkdir()
    for name in ("a", "b"):
        child = root / name
        child.mkdir()
        (child / "file.txt").write_text("content", encoding="utf-8")
    monkeypatch.setattr(bridge, "_MAX_REPOSITORY_SNAPSHOT_ENTRIES", 4)

    inventory = json.loads(bridge._directory_snapshot(root))

    assert [entry["path"] for entry in inventory] == ["a", "b"]


def test_repository_snapshot_detects_empty_ignored_directory(tmp_path):
    root = tmp_path / "ignored-directory-repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Codex test")
    _git(root, "config", "user.email", "codex-test@example.invalid")
    (root / ".gitignore").write_text("ignored-empty/\n", encoding="utf-8")
    _git(root, "add", ".gitignore")
    _git(root, "commit", "-q", "-m", "baseline")
    before = bridge._repo_snapshot(root)

    (root / "ignored-empty").mkdir()
    after = bridge._repo_snapshot(root)

    assert before[:5] == after[:5]
    assert before[5] != after[5]
    assert bridge._changed_paths_from_inventory(before[5], after[5]) == ("ignored-empty",)


def test_ignored_snapshot_fingerprints_symlink_target_without_following_it(tmp_path):
    root = tmp_path / "snapshot-root"
    root.mkdir()
    external = tmp_path / "outside.txt"
    external.write_text("outside content", encoding="utf-8")
    link = root / "ignored-link"
    try:
        link.symlink_to(external)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symbolic links are unavailable: {exc}")

    _relative, candidate = bridge._ignored_file_path(root, "ignored-link")
    fingerprint, size = bridge._ignored_file_fingerprint(candidate)

    target = os.fsencode(os.readlink(link))
    assert fingerprint.startswith(f"link:{sha256(target).hexdigest()}:mode:")
    assert size == len(target)
    assert not fingerprint.startswith(f"file:{sha256(external.read_bytes()).hexdigest()}")


def test_ignored_snapshot_rejects_junction_like_parent(tmp_path, monkeypatch):
    root = tmp_path / "snapshot-root"
    parent = root / "linked-parent"
    parent.mkdir(parents=True)
    monkeypatch.setattr(
        bridge.os.path,
        "isjunction",
        lambda value: Path(value) == parent,
        raising=False,
    )

    with pytest.raises(bridge.CodexAppServerError, match="linked or non-directory parent"):
        bridge._ignored_file_path(root, "linked-parent/file.bin")


@pytest.mark.parametrize(
    ("limit_name", "limit", "paths", "contents", "message"),
    [
        ("_MAX_IGNORED_SNAPSHOT_FILES", 1, ("a.bin", "b.bin"), (b"a", b"b"), "file-count limit"),
        ("_MAX_IGNORED_SNAPSHOT_FILE_BYTES", 2, ("a.bin",), (b"abc",), "per-file size limit"),
        ("_MAX_IGNORED_SNAPSHOT_TOTAL_BYTES", 3, ("a.bin", "b.bin"), (b"ab", b"cd"), "total size limit"),
    ],
)
def test_ignored_snapshot_enforces_inventory_limits(
    tmp_path, monkeypatch, limit_name, limit, paths, contents, message
):
    root = tmp_path / "snapshot-root"
    root.mkdir()
    for name, content in zip(paths, contents, strict=True):
        (root / name).write_bytes(content)
    monkeypatch.setattr(bridge, limit_name, limit)
    listing = b"\0".join(os.fsencode(path) for path in paths) + b"\0"
    monkeypatch.setattr(bridge, "_run_git_bytes", lambda _root, *_args: listing)

    with pytest.raises(bridge.CodexAppServerError, match=message):
        bridge._ignored_file_snapshot(root)


def test_ignored_snapshot_fails_when_file_inventory_changes_during_capture(tmp_path, monkeypatch):
    root = tmp_path / "snapshot-root"
    root.mkdir()
    (root / "ignored.bin").write_bytes(b"content")
    calls = 0

    def changing_inventory(_root, *_args):
        nonlocal calls
        calls += 1
        return b"ignored.bin\0" if calls == 1 else b""

    monkeypatch.setattr(bridge, "_run_git_bytes", changing_inventory)

    with pytest.raises(bridge.CodexAppServerError, match="list changed while its snapshot"):
        bridge._ignored_file_snapshot(root)


def test_repository_snapshot_detects_same_size_ignored_file_race(tmp_path, monkeypatch):
    root = tmp_path / "snapshot-race-repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Codex test")
    _git(root, "config", "user.email", "codex-test@example.invalid")
    (root / ".gitignore").write_text("ignored.bin\n", encoding="utf-8")
    _git(root, "add", ".gitignore")
    _git(root, "commit", "-q", "-m", "baseline")
    ignored = root / "ignored.bin"
    ignored.write_bytes(b"first")
    original_snapshot = bridge._ignored_file_snapshot
    calls = 0

    def racing_snapshot(repo_root: Path) -> str:
        nonlocal calls
        calls += 1
        result = original_snapshot(repo_root)
        if calls == 1:
            ignored.write_bytes(b"other")
        return result

    monkeypatch.setattr(bridge, "_ignored_file_snapshot", racing_snapshot)

    with pytest.raises(bridge.CodexAppServerError, match="repository state changed while its snapshot"):
        bridge._repo_snapshot(root)


def test_ignored_file_change_is_reported_in_failure_receipt(tmp_path):
    root = _root(tmp_path)
    before = _snapshot()
    after = _snapshot(ignored=({"path": "cache/ignored.bin", "fingerprint": "file:abc"},))
    states = iter([before, after])
    FakeClient.messages = [{"_protocol_error": "primary-host-failure"}]

    receipt = _engine(root, snapshot_factory=lambda root: next(states)).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.side_effect_class is SpecialistSideEffectClass.FILE_MUTATION
    assert receipt.changed_paths == ("cache/ignored.bin",)
    assert receipt.reason_code == "HOST_EXECUTION_FAILED_REPOSITORY_CHANGES_OBSERVED"
    assert "primary-host-failure" in receipt.output
    assert "cache/ignored.bin" in receipt.output


@pytest.mark.parametrize(
    ("before_kwargs", "after_kwargs", "expected_path"),
    [
        (
            {"metadata": ({"path": "config", "fingerprint": "file:old"},)},
            {"metadata": ({"path": "config", "fingerprint": "file:new"},)},
            "git-metadata:config",
        ),
        (
            {"directories": ({"path": "ignored-empty", "fingerprint": "mode:755"},)},
            {"directories": ({"path": "ignored-empty", "fingerprint": "mode:700"},)},
            "ignored-empty",
        ),
    ],
)
def test_git_metadata_and_directory_changes_are_reported_in_scoped_receipts(
    tmp_path, before_kwargs, after_kwargs, expected_path
):
    root = _root(tmp_path)
    states = iter([_snapshot(**before_kwargs), _snapshot(**after_kwargs)])
    FakeClient.messages = [{"_protocol_error": "primary-host-failure"}]

    receipt = _engine(root, snapshot_factory=lambda root: next(states)).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.side_effect_class is SpecialistSideEffectClass.FILE_MUTATION
    assert receipt.changed_paths == (expected_path,)
    assert expected_path in receipt.output
    assert "repository effects: NONE" not in receipt.output


def test_post_execution_snapshot_failure_reports_unknown_effects(tmp_path):
    root = _root(tmp_path)
    calls = 0
    FakeClient.messages = _completed_messages()

    def snapshot(root: Path):
        nonlocal calls
        calls += 1
        if calls == 1:
            return _clean_snapshot(root)
        raise OSError("post-run snapshot unavailable")

    receipt = _engine(root, snapshot_factory=snapshot).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.side_effect_class is SpecialistSideEffectClass.UNKNOWN
    assert receipt.changed_paths == ()
    assert receipt.reason_code == "HOST_EXECUTION_FAILED_EFFECTS_UNVERIFIED"
    assert "post-run snapshot unavailable" in receipt.output
    assert "codex-effects:verification-incomplete" in receipt.evidence_refs


def test_primary_execution_failure_survives_snapshot_and_cleanup_errors(tmp_path):
    root = _root(tmp_path)
    calls = 0

    class BrokenClient(FakeClient):
        def request(self, method: str, params: dict[str, object], *, timeout: int):
            self.requests.append((method, params))
            raise bridge.CodexAppServerRpcError(
                "Codex App Server RPC diagnostic: method=initialize "
                "category=child_exit elapsed_ms=12 exit_status=33"
            )

        def stop(self) -> None:
            raise RuntimeError("cleanup failure")

    def snapshot(root: Path):
        nonlocal calls
        calls += 1
        if calls == 1:
            return _clean_snapshot(root)
        raise OSError("post-run snapshot unavailable")

    receipt = _engine(root, client_factory=BrokenClient, snapshot_factory=snapshot).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.side_effect_class is SpecialistSideEffectClass.UNKNOWN
    assert receipt.reason_code == "HOST_EXECUTION_FAILED_EFFECTS_UNVERIFIED"
    assert "method=initialize category=child_exit" in receipt.output
    assert "exit_status=33" in receipt.output
    assert "cleanup failure" in receipt.output
    assert "post-run snapshot unavailable" in receipt.output


@pytest.mark.parametrize("item_type", ["fileChange", "mcpToolCall", "dynamicToolCall", "collabToolCall", "webSearch"])
def test_denied_host_activity_interrupts_and_fails_closed(tmp_path, item_type):
    root = _root(tmp_path)
    FakeClient.messages = [
        {
            "method": "item/started",
            "params": {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {"type": item_type},
            },
        },
    ]
    engine = _engine(root)
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert item_type in receipt.output
    assert FakeClient.instances[-1].interrupted is True


def test_server_approval_request_is_cancelled_and_fails_closed(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = [
        {
            "jsonrpc": "2.0",
            "id": 91,
            "method": "item/commandExecution/requestApproval",
            "params": {},
        }
    ]
    engine = _engine(root)
    receipt = engine.execute(_request(root))
    client = FakeClient.instances[-1]
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert client.responses == [(91, {"decision": "cancel"})]
    assert client.interrupted is True


def test_nonempty_diff_interrupts_and_fails_closed(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = [
        {
            "method": "turn/diff/updated",
            "params": {"threadId": "thread-1", "turnId": "turn-1", "diff": "+mutated"},
        },
    ]
    engine = _engine(root)
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "non-empty diff" in receipt.output
    assert FakeClient.instances[-1].interrupted is True


@pytest.mark.parametrize(
    "messages",
    [
        [{"_eof": True}],
        [{"_protocol_error": "bad-jsonl"}],
        [{"method": "turn/completed", "params": {"threadId": "thread-1", "turn": "bad"}}],
        [{"method": "turn/completed", "params": {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "failed"}}}],
        [{"method": "turn/completed", "params": {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "completed"}}}],
    ],
)
def test_terminal_protocol_failures_are_not_success(tmp_path, messages):
    root = _root(tmp_path)
    FakeClient.messages = messages
    engine = _engine(root)
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED


def test_timeout_maps_to_timed_out_receipt_and_interrupt(tmp_path, monkeypatch):
    root = _root(tmp_path)
    FakeClient.messages = []
    values = iter([0.0, 11.0])
    monkeypatch.setattr(bridge.time, "monotonic", lambda: next(values))
    engine = _engine(root, config=bridge.CodexAppServerConfig(turn_timeout_seconds=10))
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.TIMED_OUT
    assert receipt.reason_code == "HOST_EXECUTION_TIMED_OUT"
    assert FakeClient.instances[-1].interrupted is True


def test_non_mutating_output_flag_is_required(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages(
        {
            "summary": "analysis",
            "findings": [],
            "evidence": ["README.md"],
            "non_mutating": False,
        }
    )
    engine = _engine(root)
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "non-mutating" in receipt.output


def test_malformed_json_output_fails_closed(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = [
        {
            "method": "item/completed",
            "params": {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {"type": "agentMessage", "text": "not-json"},
            },
        },
        {
            "method": "turn/completed",
            "params": {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "completed"}},
        },
    ]
    engine = _engine(root)
    receipt = engine.execute(_request(root))
    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.reason_code == "HOST_CONSTRAINT_UNENFORCEABLE"


@pytest.mark.parametrize(
    "output",
    [
        {"non_mutating": True},
        {"summary": "analysis", "findings": [], "evidence": [], "non_mutating": True},
        {"summary": "", "findings": [], "evidence": ["README.md"], "non_mutating": True},
        {"summary": "analysis", "findings": "none", "evidence": ["README.md"], "non_mutating": True},
        {"summary": "analysis", "findings": [], "evidence": [""], "non_mutating": True},
        {"summary": "analysis", "findings": [], "evidence": ["README.md"], "non_mutating": True, "extra": "field"},
    ],
)
def test_incomplete_or_unrecognized_output_never_completes(tmp_path, output):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages(output)

    receipt = _engine(root).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert receipt.side_effect_class is SpecialistSideEffectClass.READ_ONLY


def test_unrecognized_host_item_fails_closed(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = [
        {
            "method": "item/started",
            "params": {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {"type": "futureToolCall"},
            },
        }
    ]

    receipt = _engine(root).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "unrecognized host activity" in receipt.output
    assert FakeClient.instances[-1].interrupted is True


def test_unrelated_thread_message_cannot_complete_the_active_turn(tmp_path):
    root = _root(tmp_path)
    output = json.dumps(
        {
            "summary": "unrelated result",
            "findings": [],
            "evidence": ["README.md"],
            "non_mutating": True,
        }
    )
    FakeClient.messages = [
        {
            "method": "item/completed",
            "params": {
                "threadId": "other-thread",
                "turnId": "other-turn",
                "item": {"type": "agentMessage", "text": output},
            },
        },
        {
            "method": "turn/completed",
            "params": {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "completed"}},
        },
    ]

    receipt = _engine(root).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "no final agent message" in receipt.output


def test_model_reroute_fails_closed(tmp_path):
    root = _root(tmp_path)
    FakeClient.messages = [
        {
            "method": "model/rerouted",
            "params": {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "fromModel": "gpt-6-luna",
                "toModel": "other-model",
            },
        }
    ]

    receipt = _engine(root).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "rerouted" in receipt.output
    assert FakeClient.instances[-1].interrupted is True


def test_thread_start_model_mismatch_fails_before_turn_start(tmp_path):
    root = _root(tmp_path)

    class MismatchedModelClient(FakeClient):
        def request(self, method: str, params: dict[str, object], *, timeout: int):
            result = super().request(method, params, timeout=timeout)
            if method == "thread/start":
                result["model"] = "unexpected-model"
            return result

    receipt = _engine(root, client_factory=MismatchedModelClient).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert "did not confirm the requested model" in receipt.output
    assert all(method != "turn/start" for method, _params in FakeClient.instances[-1].requests)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("reasoningEffort", "high", "requested reasoning effort"),
        ("approvalPolicy", "on-request", "never-approval policy"),
        ("sandbox", {"type": "readOnly", "networkAccess": True}, "read-only, network-disabled sandbox"),
        ("sandbox", {"type": "workspaceWrite", "networkAccess": False}, "read-only, network-disabled sandbox"),
        ("sandbox", None, "read-only, network-disabled sandbox"),
    ],
)
def test_thread_start_policy_mismatch_fails_before_turn_start(tmp_path, field, value, message):
    root = _root(tmp_path)
    FakeClient.messages = _completed_messages()

    class MismatchedPolicyClient(FakeClient):
        def request(self, method: str, params: dict[str, object], *, timeout: int):
            result = super().request(method, params, timeout=timeout)
            if method == "thread/start":
                result["reasoningEffort"] = "max"
                result[field] = value
            return result

    receipt = _engine(
        root,
        client_factory=MismatchedPolicyClient,
        config=bridge.CodexAppServerConfig(reasoning_effort="max"),
    ).execute(_request(root))

    assert receipt.status is SpecialistExecutionStatus.FAILED
    assert message in receipt.output
    assert all(method != "turn/start" for method, _params in FakeClient.instances[-1].requests)
