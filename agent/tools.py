from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Snapshot:
    """
    Minimal synthetic in-memory input.

    The opaque label is deliberately excluded from tool results
    and telemetry. It is not a path or an executable argument.
    """

    expected_count: int = 3
    observed_count: int = 2
    opaque_label: str = field(default="", repr=False)


async def inspect_snapshot_health(
    snapshot: Snapshot,
    *,
    timeout: float,
) -> dict[str, object]:
    """Read-only deterministic count check; no filesystem or network."""
    if timeout <= 0:
        raise TimeoutError

    await asyncio.sleep(0)

    if (
        type(snapshot.expected_count) is not int
        or type(snapshot.observed_count) is not int
        or not 0 <= snapshot.expected_count <= 1_000_000
        or not 0 <= snapshot.observed_count <= 1_000_000
    ):
        raise ValueError("Invalid snapshot counts")

    return {
        "evidence_id": "snapshot_health",
        "expected_count": snapshot.expected_count,
        "observed_count": snapshot.observed_count,
        "counts_match": snapshot.expected_count == snapshot.observed_count,
        "incomplete": False,
        "limitation": "Counts alone cannot establish a root cause.",
    }
