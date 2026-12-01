"""Source-preserving, synchronous NIGHTSHIFT protocol intake."""

from ._event import event_extractor
from ._extract import Clause, Intake, extract_intake, extract_spec
from ._fields import OperatorInput, ResultShape

from ._relations import Comparison, TimingConstraint

__all__ = [
    "Clause", "Comparison", "Intake", "OperatorInput", "ResultShape", "TimingConstraint",
    "event_extractor", "extract_intake", "extract_spec",
]
