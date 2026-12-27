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

from lemma.change_points import detect_mean_shifts
from lemma.decomposition import pca_project
from lemma.kalman import kalman_filter
from lemma.regression import theil_sen_fit

from vista.series import Series, Table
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


class segments:  # noqa: N801 - an adapter is named for the method it watches
    """Watch an optimal partition decide where a series changes level.

    The whole boundary set travels on every step, not a count: a boundary that
    MOVES when a later observation arrives is the thing worth watching, and a
    count of five cannot show that the fourth one jumped.
    """

    stage = "detect_mean_shifts"
    view = "segments"

    def __init__(self, series: Series, *, penalty: float, min_segment_length: int = 5) -> None:
        self.series = series
        self.parameters = {
            "penalty": float(penalty),
            "min_segment_length": float(min_segment_length),
        }

    @property
    def _min_length(self) -> int:
        return max(int(self.parameters["min_segment_length"]), 1)

    def _call(self, upto: int) -> dict:
        """Lemma's own partitioner, over the observations up to `upto`."""
        return detect_mean_shifts(
            list(self.series.values[:upto]),
            penalty=self.parameters["penalty"],
            min_segment_length=self._min_length,
        )

    def steps(self) -> Iterator[Step]:
        decided: list[int] = []
        for n, (label, observation) in enumerate(zip(self.series.labels, self.series.values)):
            if n + 1 < self._min_length:
                # Too few observations for the method to answer. Say nothing
                # rather than drawing a boundary nobody decided.
                yield Step(
                    stage=self.stage,
                    step=n,
                    t=label,
                    values={"observation": observation},
                    state={"segment_mean": None, "boundaries": 0.0, "revised": 0.0},
                    view=self.view,
                )
                continue
            result = self._call(n + 1)
            boundaries = [int(b) for b in result["breakpoints"]]
            # A comparison of two of Lemma's own answers -- not a statistic.
            # A boundary that disappeared or moved is a RE-DECISION; one merely
            # added at the end is the partition growing, which is not the same.
            revised = any(b not in boundaries for b in decided)
            decided = boundaries
            yield Step(
                stage=self.stage,
                step=n,
                t=label,
                values={"observation": observation},
                state={
                    "segment_mean": result["segments"][-1]["mean"],
                    "boundaries": float(len(boundaries)),
                    "revised": 1.0 if revised else 0.0,
                    "within_segment_sse": result["within_segment_sse"],
                },
                marks=tuple(float(b) for b in boundaries),
                view=self.view,
            )

    def whole_series(self) -> dict:
        """One call over everything. The test that Vista partitioned nothing."""
        return self._call(len(self.series))

    def rebuild(self, parameters: dict) -> "segments":
        return segments(
            self.series,
            penalty=parameters["penalty"],
            min_segment_length=int(parameters["min_segment_length"]),
        )


class projection:  # noqa: N801 - an adapter is named for the method it watches
    """Watch principal axes turn as records arrive, in 2D or 3D.

    Every point and every axis here is Lemma's: the adapter re-calls
    ``pca_project`` over the records so far and emits the newest score plus the
    axes that call returned.
    """

    stage = "pca_project"
    view = "cloud"

    def __init__(self, table: Table, *, components: int = 3, standardize: bool = False) -> None:
        if len(table.columns) < 2:
            raise ValueError("a cloud needs at least two numeric columns")
        self.table = table
        self.rows = table.rows()
        self.parameters = {
            "components": float(min(components, len(table.columns))),
            "standardize": 1.0 if standardize else 0.0,
        }

    @property
    def _components(self) -> int:
        return max(int(self.parameters["components"]), 2)

    def _call(self, upto: int) -> dict:
        return pca_project(
            self.rows[:upto],
            n_components=self._components,
            standardize=bool(self.parameters["standardize"]),
        )

    def steps(self) -> Iterator[Step]:
        wanted = self._components
        for n, label in enumerate(self.table.labels):
            if n + 1 <= wanted:
                yield Step(
                    stage=self.stage,
                    step=n,
                    t=label,
                    values={"c1": None, "c2": None, "c3": None},
                    state={},
                    view=self.view,
                )
                continue
            result = self._call(n + 1)
            score = result["scores"][-1]
            ratios = result["explained_variance_ratio"]
            state: dict[str, float] = {}
            for axis, direction in enumerate(result["components"][:wanted], start=1):
                state[f"explained_{axis}"] = ratios[axis - 1]
                for feature, weight in enumerate(direction[:3], start=1):
                    state[f"axis{axis}_f{feature}"] = weight
            yield Step(
                stage=self.stage,
                step=n,
                t=label,
                values={
                    "c1": score[0],
                    "c2": score[1] if len(score) > 1 else None,
                    "c3": score[2] if len(score) > 2 else None,
                },
                state=state,
                view=self.view,
            )

    def whole_table(self) -> dict:
        return self._call(len(self.rows))

    def rebuild(self, parameters: dict) -> "projection":
        return projection(
            self.table,
            components=int(parameters["components"]),
            standardize=bool(parameters["standardize"]),
        )


class fit:  # noqa: N801 - an adapter is named for the method it watches
    """Watch a Theil-Sen line settle as the cloud fills in.

    The same view as the projection, a different method behind it: the cloud is
    not a one-method view, and the renderer never learns which made it.
    """

    stage = "theil_sen_fit"
    view = "cloud"

    def __init__(self, table: Table, *, x: str | None = None, y: str | None = None) -> None:
        names = list(table.columns)
        if len(names) < 2:
            raise ValueError("a fitted line needs two numeric columns")
        self.table = table
        self.x_name = x or names[0]
        self.y_name = y or names[1]
        for name in (self.x_name, self.y_name):
            if name not in table.columns:
                raise ValueError(f"{table.name} has no column {name!r}; it has {', '.join(names)}")
        self.x = table.columns[self.x_name]
        self.y = table.columns[self.y_name]
        self.parameters: dict[str, float] = {}

    def _call(self, upto: int) -> dict:
        return theil_sen_fit(list(self.x[:upto]), list(self.y[:upto]))

    def steps(self) -> Iterator[Step]:
        for n, label in enumerate(self.table.labels):
            try:
                result = self._call(n + 1)
            except ValueError:
                # Lemma refuses a fit it cannot make -- one point, or a column
                # that has not varied yet. The point is still drawn; the line
                # simply is not there until the method has an answer, which is
                # the honest thing for the page to show.
                yield Step(
                    stage=self.stage,
                    step=n,
                    t=label,
                    values={"c1": self.x[n], "c2": self.y[n], "c3": None},
                    state={},
                    view=self.view,
                )
                continue
            yield Step(
                stage=self.stage,
                step=n,
                t=label,
                values={"c1": self.x[n], "c2": self.y[n], "c3": None},
                state={
                    "slope": result["slope"],
                    "intercept": result["intercept"],
                    "pairs": float(result["pair_count"]),
                },
                view=self.view,
            )

    def whole_table(self) -> dict:
        return self._call(len(self.x))
