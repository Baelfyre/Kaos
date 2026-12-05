"""Tests for MCP execution receipt metadata (io.orchestra/executionReceipt)."""

from __future__ import annotations

# @codebase_provenance_JEO
# @codebase_rights_JEO

from pathlib import Path
from types import SimpleNamespace

from orchestra_runtime.mcp_specialist_execution import (
    build_mcp_stdio_transport_with_specialist_execution,
)
from orchestra_runtime.mcp_transport import (
    MCP_EXECUTION_RECEIPT_META_KEY,
    MCP_PROTOCOL_VERSION,
    MCP_PROTOCOL_VERSION_META_KEY,
    MCP_SERVER_INFO_META_KEY,
    McpToolTransport,
    build_mcp_stdio_transport,
)
from tests.runtime.test_mcp_specialist_execution import McpDeterministicEngine


ROOT = Path(__file__).resolve().parents[2]


def _call_params(name: str, prompt: str) -> dict[str, object]:
    return {
        "name": name,
        "arguments": {"prompt": prompt},
        "_meta": {
            MCP_PROTOCOL_VERSION_META_KEY: MCP_PROTOCOL_VERSION,
            "io.modelcontextprotocol/clientInfo": {"name": "pytest", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {},
        },
    }


def test_default_route_only_mcp_call_emits_route_acknowledged_receipt() -> None:
    transport = build_mcp_stdio_transport(ROOT, backing_adapter="codex")
    result = transport.call_tool(_call_params("conductor", "route a simple documentation check"))
    assert result["isError"] is False
    assert MCP_SERVER_INFO_META_KEY in result["_meta"]
    receipt = result["_meta"][MCP_EXECUTION_RECEIPT_META_KEY]
    assert receipt == {
        "schema_version": "orchestra.mcp-execution-receipt.v1",
        "route_kind": "ROUTE_ONLY_ACKNOWLEDGMENT",
        "receipt_status": "ROUTE_ACKNOWLEDGED",
        "substantive_execution": False,
        "independent_review_completed": False,
        "governance_clearance": False,
        "governance_status": "NOT_REQUIRED",
    }


def test_specialist_engine_mcp_call_emits_executed_with_evidence_receipt() -> None:
    McpDeterministicEngine.requests.clear()
    transport = build_mcp_stdio_transport_with_specialist_execution(
        ROOT,
        execution_engine_factory=McpDeterministicEngine,
        backing_adapter="codex",
    )
    result = transport.call_tool(_call_params("conductor", "route task"))
    assert result["isError"] is False
    assert MCP_SERVER_INFO_META_KEY in result["_meta"]
    receipt = result["_meta"][MCP_EXECUTION_RECEIPT_META_KEY]
    assert receipt["route_kind"] == "SPECIALIST_EXECUTION"
    assert receipt["receipt_status"] == "EXECUTED_WITH_EVIDENCE"
    assert receipt["substantive_execution"] is True
    assert receipt["independent_review_completed"] is False
    assert receipt["governance_clearance"] is False


def test_blocked_and_failed_mcp_results_emit_blocked_or_failed_receipts() -> None:
    transport = build_mcp_stdio_transport(ROOT, backing_adapter="codex")
    blocked_result = transport.call_tool(_call_params("dagger", "run chaos resilience test"))
    assert blocked_result["isError"] is True
    blocked_receipt = blocked_result["_meta"][MCP_EXECUTION_RECEIPT_META_KEY]
    assert blocked_receipt["route_kind"] == "BLOCKED"
    assert blocked_receipt["receipt_status"] == "BLOCKED_POLICY"
    assert blocked_receipt["substantive_execution"] is False
    assert blocked_receipt["independent_review_completed"] is False
    assert blocked_receipt["governance_clearance"] is False

    # Stub an allowed-governance execution failure (no new production hook needed).
    failed_stub = SimpleNamespace(
        success=False,
        validation=SimpleNamespace(allowed=True, status="APPROVED"),
    )
    failed_receipt = McpToolTransport._execution_receipt(failed_stub, None)
    assert failed_receipt["route_kind"] == "BLOCKED"
    assert failed_receipt["receipt_status"] == "FAILED"
    assert failed_receipt["substantive_execution"] is False


def test_runtime_contract_error_in_mcp_call_tool_emits_blocked_receipt() -> None:
    from orchestra_runtime.errors import RuntimeContractError

    transport = build_mcp_stdio_transport(ROOT, backing_adapter="codex")
    real_executor, adapter = transport._runtime_factory()

    class _FailingExecutor:
        composition = real_executor.composition

        def execute(self, adapter, prompt, metadata):
            raise RuntimeContractError("blocked", "UNTRUSTED_EXECUTION_CONTEXT")

    wrapped = McpToolTransport(lambda: (_FailingExecutor(), adapter), server_name="orchestra", server_version="1.12.1")
    result = wrapped.call_tool(_call_params("conductor", "route task"))
    assert result["isError"] is True
    receipt = result["_meta"][MCP_EXECUTION_RECEIPT_META_KEY]
    assert receipt["route_kind"] == "BLOCKED"
    assert receipt["receipt_status"] == "BLOCKED_POLICY"
    assert receipt["substantive_execution"] is False
    assert receipt["governance_status"] == "UNTRUSTED_EXECUTION_CONTEXT"
