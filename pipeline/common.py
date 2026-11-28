"""Shared paths, projection and world-coordinate helpers for the BC Civ pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
OUT = ROOT / "web" / "data"
WORK = ROOT / "raw" / "_work"  # intermediate products (gitignored with raw/)

CRS = "EPSG:3005"  # NAD83 / BC Albers

# Hex levels: centre spacing in km. L0 provincial, L1 regional, L2 local.
LEVELS = [12.0, 6.0, 3.0]
# km of neighbouring land shown around BC's bounding box.
MARGIN_KM = 70.0

VINTAGE = "2021 Census"


def to_3005(src_crs: str):
    return Transformer.from_crs(src_crs, CRS, always_xy=True)


class World:
    """World coordinates: km from the top-left of the map, y down."""

    def __init__(self, x_offset_m: float, y_offset_m: float, width: float, height: float):
        self.x_offset_m = x_offset_m
        self.y_offset_m = y_offset_m
        self.width = width
        self.height = height

    @classmethod
    def from_bc_bounds(cls, minx, miny, maxx, maxy) -> "World":
        m = MARGIN_KM * 1000
        x0, y1 = minx - m, maxy + m
        return cls(x0, y1, (maxx + m - x0) / 1000.0, (y1 - (miny - m)) / 1000.0)

    def xy(self, e, n):
        """BC Albers metres → world km."""
        e = np.asarray(e, dtype=np.float64)
        n = np.asarray(n, dtype=np.float64)
        return (e - self.x_offset_m) / 1000.0, (self.y_offset_m - n) / 1000.0

    def en(self, x, y):
        """World km → BC Albers metres."""
        return self.x_offset_m + np.asarray(x) * 1000.0, self.y_offset_m - np.asarray(y) * 1000.0

    def to_json(self):
        return {"width": round(self.width, 3), "height": round(self.height, 3), "crs": CRS,
                "x_offset_m": self.x_offset_m, "y_offset_m": self.y_offset_m}

    @classmethod
    def load(cls) -> "World":
        d = json.loads((WORK / "world.json").read_text())
        return cls(d["x_offset_m"], d["y_offset_m"], d["width"], d["height"])

    def save(self):
        WORK.mkdir(parents=True, exist_ok=True)
        (WORK / "world.json").write_text(json.dumps(self.to_json()))


def write_json(name: str, obj, compact=True):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{name}.json"
    p.write_text(json.dumps(obj, separators=(",", ":") if compact else None, ensure_ascii=False, allow_nan=False))
    print(f"  wrote {p.relative_to(ROOT)} ({p.stat().st_size / 1e3:.0f} kB)")


def clean(v):
    """JSON-safe scalar: NaN/inf → None, numpy → python."""
    if v is None:
        return None
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if not np.isfinite(f) else f
    if isinstance(v, np.integer):
        return int(v)
    return v
