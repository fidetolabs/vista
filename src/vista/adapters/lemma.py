"""The Lemma adapter: import the library and call it.

Lemma is a Python package, so Vista walks in the front door rather than over
MCP. **No change to Lemma is needed**: its functions already return a value for
every point, so the adapter calls the shipped function on the data up to step
*n* and emits the newest element of its per-step arrays.

Nothing in this file computes a statistic. The band is two sums of numbers
Lemma returned.
"""
from __future__ import annotations

import math
from typing import Iterator

from lemma.kalman import kalman_filter

from vista.series import Series
from vista.step import Step


class kalman:  # noqa: N801 - an adapter is named for the method it watches
    """Watch a scalar Kalman filter follow a real series, one observation at a time."""

    stage = "kalman_filter"
    view = "line_band"

    def __init__(
        self,
        series: Series,
        *,
        process_variance: float,
        measurement_variance: float,
        initial_mean: float | None = None,
        initial_variance: float | None = None,
        band_sigmas: float = 2.0,
    ) -> None:
        self.series = series
        self.parameters = {
            "process_variance": float(process_variance),
            "measurement_variance": float(measurement_variance),
            "initial_mean": float(series.values[0] if initial_mean is None else initial_mean),
            "initial_variance": float(
                measurement_variance if initial_variance is None else initial_variance
            ),
        }
        self.band_sigmas = float(band_sigmas)

    def _call(self, upto: int) -> dict:
        """Lemma's own function, over the observations up to and including `upto`."""
        return kalman_filter(list(self.series.values[:upto]), **self.parameters)

    def steps(self) -> Iterator[Step]:
        for n, (label, observation) in enumerate(zip(self.series.labels, self.series.values)):
            result = self._call(n + 1)
            filtered_mean = result["filtered_means"][-1]
            filtered_variance = result["filtered_variances"][-1]
            spread = self.band_sigmas * math.sqrt(filtered_variance)
            yield Step(
                stage=self.stage,
                step=n,
                t=label,
                values={"observation": observation},
                state={
                    "predicted_mean": result["predicted_means"][-1],
                    "filtered_mean": filtered_mean,
                    "variance": filtered_variance,
                    "gain": result["kalman_gains"][-1],
                    "band_low": filtered_mean - spread,
                    "band_high": filtered_mean + spread,
                },
                view=self.view,
            )

    def rebuild(self, parameters: dict) -> "kalman":
        """The same series, a new set of dial values, from the first observation."""
        return kalman(self.series, band_sigmas=self.band_sigmas, **parameters)

    def whole_series(self) -> dict:
        """One call over everything. The test that Vista computed none of it."""
        return self._call(len(self.series))
