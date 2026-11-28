"""usaciv's hex grid: pointy-top, "odd-r" offset layout (odd rows shifted right). Mirrors web/js/hex.js.

Cell (col, row) has its centre at x = W·(col + 0.5·(row & 1)), y = H·row, with W = √3·R and H = 1.5·R.

Units. The frontend's art is tuned for a hex radius of 25 map units (line widths, label sizes and so on are
absolute), and for usaciv a map unit is one km. BC is far smaller than the lower 48, so we use smaller hexes
(R_KM) and scale our coordinates: one map unit = R_KM / 25 km. Everything here works in km; `to_map` converts for
output, and the grid is written with radius 25.
"""

from __future__ import annotations

import numpy as np

SQRT3 = np.sqrt(3.0)
MAP_RADIUS = 25.0
R_KM = 8.0  # hex radius in km: about 166 km² per hex, some 5,700 hexes of BC land
K = MAP_RADIUS / R_KM  # map units per km

# Neighbour offsets in direction order E, SE, SW, W, NW, NE (y down).
_NB = (
    ((1, 0), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1)),  # even rows
    ((1, 0), (1, 1), (0, 1), (-1, 0), (0, -1), (1, -1)),  # odd rows
)


def to_map(v):
    """km → map units."""
    return np.asarray(v, dtype=float) * K


class HexGrid:
    def __init__(self, width_km: float, height_km: float, radius_km: float = R_KM):
        self.r = radius_km
        self.cols = int(np.ceil(width_km / (SQRT3 * radius_km))) + 1
        self.rows = int(np.ceil(height_km / (1.5 * radius_km))) + 1
        self.size = self.cols * self.rows
        idx = np.arange(self.size)
        self.col, self.row = idx % self.cols, idx // self.cols
        self.cx = SQRT3 * self.r * (self.col + 0.5 * (self.row & 1))
        self.cy = 1.5 * self.r * self.row
        self.area_km2 = 1.5 * SQRT3 * self.r ** 2
        nb = np.full((self.size, 6), -1, dtype=np.int64)
        for parity in (0, 1):
            m = (self.row & 1) == parity
            for d, (dc, dr) in enumerate(_NB[parity]):
                c, r = self.col[m] + dc, self.row[m] + dr
                ok = (c >= 0) & (c < self.cols) & (r >= 0) & (r < self.rows)
                vals = np.where(ok, r * self.cols + c, -1)
                nb[np.nonzero(m)[0], d] = vals
        self.nb = nb

    def cell_at(self, x, y):
        """Cell index for each point (km); −1 outside the grid. Same rounding as web/js/hex.js."""
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        q = (SQRT3 / 3 * x - y / 3) / self.r
        r = (2 / 3 * y) / self.r
        cx, cz = q, r
        cy = -cx - cz
        rx, ry, rz = np.floor(cx + 0.5), np.floor(cy + 0.5), np.floor(cz + 0.5)
        dx, dy, dz = np.abs(rx - cx), np.abs(ry - cy), np.abs(rz - cz)
        a = (dx > dy) & (dx > dz)
        b = ~a & (dy <= dz)
        rx = np.where(a, -ry - rz, rx)
        rz = np.where(b, -rx - ry, rz)
        row = rz.astype(np.int64)
        col = (rx + (row - (row & 1)) // 2).astype(np.int64)
        ok = (col >= 0) & (col < self.cols) & (row >= 0) & (row < self.rows)
        return np.where(ok, row * self.cols + col, -1)

    def any_neighbour(self, flag: np.ndarray) -> np.ndarray:
        """True for cells with at least one neighbour where `flag` is true."""
        return np.where(self.nb >= 0, flag[np.maximum(self.nb, 0)], False).any(axis=1)

    def to_dict(self):
        return {"radius": MAP_RADIUS, "cols": self.cols, "rows": self.rows}
