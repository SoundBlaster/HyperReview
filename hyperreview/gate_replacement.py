"""Which terminal job may retire an earlier automatic gate on the same PR?"""

from dataclasses import dataclass
from typing import final

from specification_core import Specification, TraceRecorder


@dataclass(frozen=True, slots=True)
class Replacement:
    status: str
    outcome: str | None
    preview: str
    earlier_preview: str
    revision_changed: bool


@final
class MayRetireGate(Specification[Replacement]):
    __slots__ = ()

    def __init__(self):
        super().__init__("automatic_gate_terminal_replacement")
        self._seal()

    def _evaluate(self, candidate: Replacement, recorder: TraceRecorder | None) -> bool:
        del recorder
        terminal = candidate.status, candidate.outcome, candidate.preview
        if terminal == ("completed", "preview_ready", "preview_ready"):
            return True
        return (terminal == ("failed_released", "failed", "failed")
                and candidate.earlier_preview == "stale" and candidate.revision_changed)
