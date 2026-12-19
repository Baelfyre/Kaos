# Adaptive Specialist Concurrency

Status: candidate policy for PR #1024; not active on main

## Root cause

The AWF planner treated `ExecutionBudget.defaults.max_parallel_specialists` as a fixed planning ceiling. The canonical budget defaults it to one, and the specialist selector used that value to truncate parallel groups. The existing progression-mode resolver also carries a `concurrency_cap`, but that control is separate from the Saver, Standard, and Extreme swarm resource modes. The repository had no swarm-specific mode/cap contract, so normal Conductor routing had no validated input to select a larger group.

This left two different failures:

- Deterministic AWF plans stayed sequential even when a swarm run needed a larger group.
- The earlier live all-specialist attempt launched 13 specialists at once; four returned provider `RESOURCE_EXHAUSTED` (HTTP 429). That is evidence of unpaced fan-out exceeding the available capacity for that run, not evidence that every specialist must always run serially.

Earlier descriptions treated Saver, Standard, and Extreme as fixed worker-count tiers. This candidate treats them as resource preferences and does not encode a fixed specialist count for any of them.

## Candidate behavior

- The OEE default of one remains the fallback when no valid swarm mode and run cap are established.
- Conductor reads separate `swarm_mode` and `swarm_concurrency_cap` values from route metadata. The progression-mode `concurrency_cap` does not affect swarm fan-out.
- The cap is a ceiling, not a target. A parallel group is sized as the minimum of the cap, independently identified work units, and distinct eligible specialist roles.
- Required specialists remain in the full workflow even when they are sequenced across separate groups.
- Dependent coordination, implementation, validation, and transition work remains sequenced under its existing ownership and authority contracts.
- A missing swarm mode ignores an unbound cap; a selected mode without a cap falls back to one. A malformed cap or unknown swarm mode is rejected.
- Dispatcher requirement, outside this AWF change: on provider resource exhaustion, stop launching new work, retain completed specialist results, and resume only after capacity is available. AWF plans groups; it does not detect provider limits or implement a live dispatch queue.

## Deterministic coverage

The focused routing tests use no AI model calls or live specialist tools. They route all 13 non-Conductor specialists, then check that the concurrent group adapts to independent work and the explicit cap for Saver, Standard, and Extreme. They also check that the normal RouterService entry point forwards route metadata, that a single-owner task does not fan out, that an unbound cap stays at the OEE fallback, and that invalid caps fail closed.

The tests verify planning behavior only. A live host/provider run is still needed to measure actual capacity and confirm provider backpressure behavior before any production concurrency policy is activated.

## Validation

- `python -m pytest -q tests/runtime`: 3,946 passed; 77 subtests passed.
- `python -m pytest -q tests/behavior`: 655 passed; 1 skipped; 215 subtests passed.
- `python scripts/validate_machine_contracts.py`: `ORCHESTRA_MACHINE_CONTRACTS=PASS`.
- `python scripts/validation/validate_architecture_boundaries.py`: `RUNTIME_ARCHITECTURE_BOUNDARIES=PASS`.
- No AI model calls or live specialist invocations were made. Provider capacity and dispatcher backpressure remain unqualified.
