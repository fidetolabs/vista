"""Adapters know the tools. Nothing else in Vista does."""
from vista.adapters.lemma import fit, kalman, projection, segments

__all__ = ["fit", "kalman", "projection", "segments"]
