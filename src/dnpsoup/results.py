"""Read the ``.result`` files dnpsoup_exec writes.

Format: a ``# <Kind>:`` header (plus optional ``# col,col`` lines) followed by
comma-separated numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from os import PathLike

import numpy as np

_COLUMNS = {
    "Intensity": ("intensity",),
    "PowderIntensity": ("intensity",),
    "BuildUp": ("time", "intensity"),
    "PowderBuildUp": ("time", "intensity"),
    "PowderBuildUpEnhancement": ("time", "intensity"),
    "Field Profile": ("x", "intensity"),  # x is B0 (T) or microwave frequency (Hz)
    "scan1d": ("value", "intensity"),
    "Scan2d": ("value1", "value2", "intensity"),
    "Eigen Values": (),
}

_KIND_TO_TASK = {
    "Field Profile": "FieldProfile",
    "Scan2d": "scan2d",
    "Eigen Values": "EigenValues",
}


@dataclass
class Result:
    task: str
    columns: tuple[str, ...]
    data: np.ndarray = field(repr=False)

    @property
    def value(self) -> float:
        """The single number of an Intensity / PowderIntensity result."""
        if self.data.size != 1:
            raise ValueError(f"{self.task} result has {self.data.size} values, not one")
        return float(self.data.reshape(-1)[0])

    def __getitem__(self, column: str) -> np.ndarray:
        return self.data[:, self.columns.index(column)]

    def to_pandas(self):  # pragma: no cover - optional dependency
        import pandas as pd

        if self.data.ndim == 1 or not self.columns:
            return pd.DataFrame(np.atleast_2d(self.data))
        return pd.DataFrame(self.data, columns=list(self.columns))


def parse_result(text: str) -> Result:
    kind = None
    header_columns: tuple[str, ...] | None = None
    rows: list[list[float]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            label = line.lstrip("#").strip()
            if kind is not None and "," in label:
                header_columns = tuple(c.strip() for c in label.split(","))
            elif kind is None and label.endswith(":"):
                kind = label[:-1].strip()
            elif kind is None:
                # "# Intensity: 0.123" on one line
                head, _, rest = label.partition(":")
                kind = head.strip()
                if rest.strip():
                    rows.append([float(v) for v in rest.split(",")])
            continue
        rows.append([float(v) for v in line.split(",")])
    if kind is None:
        raise ValueError("not a DNPSOUP result: no '# <Task>:' header")
    columns = header_columns or _COLUMNS.get(kind, ())
    data = np.array(rows, dtype=float)
    if columns:
        if len(columns) == 1:
            data = data.reshape(-1)
        elif not rows:
            data = data.reshape(0, len(columns))
    return Result(task=_KIND_TO_TASK.get(kind, kind), columns=columns, data=data)


def load_result(path: str | PathLike[str]) -> Result:
    with open(path, encoding="utf-8") as f:
        return parse_result(f.read())
