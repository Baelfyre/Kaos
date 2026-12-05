"""Fail-closed capability inventory producer when no trusted host bridge exists."""

# @codebase_provenance_JEO
# @codebase_rights_JEO

from __future__ import annotations

from ...application.ports.capability_inventory_producer import (
    CapabilityInventoryReadResult,
    CapabilityInventoryReadStatus,
)
from ...domain.adaptive.capability_inventory import (
    CapabilityDiscoveryDisposition,
    CapabilityDiscoveryTrigger,
    CapabilityInventoryIdentity,
    plan_capability_discovery,
)


class UnavailableCapabilityInventoryProducer:
    """Report unknown inventory without probing or contacting a host."""

    def read_cached_snapshot(self) -> CapabilityInventoryReadResult:
        return CapabilityInventoryReadResult(
            CapabilityInventoryReadStatus.UNKNOWN,
            limitations=("No trusted host inventory producer is configured.",),
        )


class PreflightCapabilityInventoryProducer:
    """Serve a preflight-captured snapshot; refresh only when triggered by new evidence."""

    def __init__(
        self,
        initial_snapshot: CapabilityInventoryReadResult | None = None,
    ) -> None:
        self._snapshot = initial_snapshot or UnavailableCapabilityInventoryProducer().read_cached_snapshot()

    def read_cached_snapshot(self) -> CapabilityInventoryReadResult:
        return self._snapshot

    def refresh_if_warranted(
        self,
        *,
        trigger: CapabilityDiscoveryTrigger | None,
        current_identities: tuple[CapabilityInventoryIdentity, ...] = (),
        evaluated_at: str,
        refreshed_snapshot: CapabilityInventoryReadResult | None = None,
    ) -> tuple[bool, CapabilityInventoryReadResult]:
        if trigger is None:
            return False, self._snapshot
        plan = plan_capability_discovery(
            trigger,
            cached_observations=self._snapshot.descriptors,
            current_identities=current_identities,
            evaluated_at=evaluated_at,
        )
        if plan.disposition is not CapabilityDiscoveryDisposition.TARGETED_DISCOVERY:
            return False, self._snapshot
        if refreshed_snapshot is not None:
            self._snapshot = refreshed_snapshot
        return True, self._snapshot


__all__ = [
    "PreflightCapabilityInventoryProducer",
    "UnavailableCapabilityInventoryProducer",
]
