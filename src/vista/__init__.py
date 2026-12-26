"""Vista: watch a pipeline run, instead of reading what it returned.

Vista computes nothing. Every number it draws comes from the tool's own shipped
code; this package only carries steps from a source to a screen.
"""
from vista.step import VIEWS, Step, StepRejected, StepRingFull
from vista.session import Session
from vista.series import Series, read_csv

__all__ = [
    "VIEWS", "Step", "StepRejected", "StepRingFull", "Session", "Series", "read_csv",
]
__version__ = "0.1.0"
