"""Shared raster helpers: outlines of land, a fine raster for vector layers, and reading windows of big rasters
as point samples. Each pixel or sample is assigned to a hex with the grid's `cell_at`, and per-hex statistics come
from bincount."""

from __future__ import annotations

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio import features
from rasterio.transform import from_origin
from rasterio.windows import from_bounds
from rasterio.enums import Resampling

from common import CRS, World, to_3005
import sources as S

FINE_M = 250.0  # vector rasterisation resolution (m)


def load_land():
    """Polygons with an owner id: 1 = BC, 2.. = neighbours. Neighbours come first so BC's detailed coastline
    (rasterised last) wins where the outlines overlap. Returns (gdf in EPSG:3005, owner names, BC polygons)."""
    coast = gpd.read_file(S.path("bc_coast")).set_crs(CRS, allow_override=True)
    coast = coast[coast["QCST_TAG"].isin(["MAINLAND", "ISLAND"])].to_crs(CRS)
    bc = gpd.GeoDataFrame({"owner": np.ones(len(coast), int)}, geometry=coast.geometry.values, crs=CRS)
    owners = ["None", "British Columbia"]
    parts = []
    ne = gpd.read_file(S.path("ne_admin1")).to_crs(CRS)
    for code, name in [("CA-AB", "Alberta"), ("CA-YT", "Yukon"), ("CA-NT", "Northwest Territories"),
                       ("US-WA", "Washington"), ("US-ID", "Idaho"), ("US-MT", "Montana"), ("US-AK", "Alaska")]:
        g = ne[ne["iso_3166_2"] == code]
        if len(g):
            owners.append(name)
            parts.append(gpd.GeoDataFrame({"owner": np.full(len(g), len(owners) - 1)}, geometry=g.geometry.values, crs=CRS))
    land = gpd.GeoDataFrame(pd.concat(parts + [bc], ignore_index=True), geometry="geometry", crs=CRS)
    return land, owners, bc


def load_lakes():
    frames = []
    for key in ("ne_lakes", "ne_lakes_na"):
        try:
            frames.append(gpd.read_file(S.path(key)).to_crs(CRS)[["geometry"]])
        except Exception as e:  # optional supplement
            print(f"  ({key} skipped: {e})")
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs=CRS)


def read_wfs(key):
    # BC WFS GeoJSON is in BC Albers without a crs member (readers would assume WGS84)
    return gpd.read_file(S.path(key)).set_crs(CRS, allow_override=True)


class Fine:
    """A fine raster in BC Albers covering the world, used for vector layers."""

    def __init__(self, world: World, res=FINE_M):
        self.res = res
        self.w = int(np.ceil(world.width * 1000 / res))
        self.h = int(np.ceil(world.height * 1000 / res))
        self.transform = from_origin(world.x_offset_m, world.y_offset_m, res, res)
        # pixel centres in world km
        self.xs = (np.arange(self.w) + 0.5) * res / 1000.0
        self.ys = (np.arange(self.h) + 0.5) * res / 1000.0

    def rasterize(self, shapes, dtype, fill=0):
        return features.rasterize(shapes, out_shape=(self.h, self.w), transform=self.transform, fill=fill, dtype=dtype)

    def cells(self, grid: "object"):
        """Cell index for every fine pixel, row by row (int32, −1 off-grid)."""
        out = np.empty((self.h, self.w), dtype=np.int32)
        xs = self.xs
        for r in range(0, self.h, 256):
            rr = np.arange(r, min(r + 256, self.h))
            X = np.broadcast_to(xs, (len(rr), self.w)).ravel()
            Y = np.repeat(self.ys[rr], self.w)
            out[rr] = grid.cell_at(np.ascontiguousarray(X), np.ascontiguousarray(Y)).reshape(len(rr), self.w)
        return out


def majority(cell_ids: np.ndarray, labels: np.ndarray, n: int, nodata: int):
    """Most common label per cell (ignoring nodata). Returns (label per cell, share of that label)."""
    m = (cell_ids >= 0) & (labels != nodata)
    c = cell_ids[m].astype(np.int64)
    lab = labels[m].astype(np.int64)
    key = c * (int(lab.max()) + 1 if lab.size else 1) + lab
    uk, counts = np.unique(key, return_counts=True)
    K = int(lab.max()) + 1 if lab.size else 1
    cc, ll = uk // K, uk % K
    order = np.lexsort((-counts, cc))
    cc, ll, counts = cc[order], ll[order], counts[order]
    first = np.ones(len(cc), bool)
    first[1:] = cc[1:] != cc[:-1]
    out = np.full(n, nodata, dtype=np.int64)
    out[cc[first]] = ll[first]
    tot = np.bincount(cell_ids[cell_ids >= 0], minlength=n)
    share = np.zeros(n, np.float32)
    share[cc[first]] = counts[first] / np.maximum(tot[cc[first]], 1)
    return out, share


def raster_points(path, world: World, bbox_ll, decimate_to_m: float, crs: str = CRS):
    """Read a raster window around BC, decimated to roughly `decimate_to_m`, returning (x_km, y_km, values).
    `crs` is the projection the world's offsets are in (BC Albers unless given)."""
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", GDAL_HTTP_MULTIRANGE="YES",
                      GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES", VSI_CACHE="TRUE"), rasterio.open(path) as ds:
        src_crs = ds.crs.to_string()
        if ds.crs.is_geographic:
            win = from_bounds(*bbox_ll, transform=ds.transform)
        else:
            from pyproj import Transformer
            t = Transformer.from_crs("EPSG:4326", src_crs, always_xy=True)
            # sample the bbox edges densely: Lambert projections bulge
            lo = np.linspace(bbox_ll[0], bbox_ll[2], 50)
            la = np.linspace(bbox_ll[1], bbox_ll[3], 50)
            bx = np.concatenate([lo, lo, np.full(50, bbox_ll[0]), np.full(50, bbox_ll[2])])
            by = np.concatenate([np.full(50, bbox_ll[1]), np.full(50, bbox_ll[3]), la, la])
            xs, ys = t.transform(bx, by)
            win = from_bounds(min(xs), min(ys), max(xs), max(ys), transform=ds.transform)
        win = win.round_offsets().round_lengths().intersection(rasterio.windows.Window(0, 0, ds.width, ds.height))
        # source pixel size in metres (approx)
        px = abs(ds.transform.a) * (111_000 * 0.6 if ds.crs.is_geographic else 1.0)
        f = max(1, int(round(decimate_to_m / px)))
        out_h, out_w = int(win.height // f), int(win.width // f)
        data = ds.read(1, window=win, out_shape=(out_h, out_w), resampling=Resampling.nearest)
        wt = ds.window_transform(win) * rasterio.Affine.scale(win.width / out_w, win.height / out_h)
        nodata = ds.nodata
    cols, rows = np.meshgrid(np.arange(out_w) + 0.5, np.arange(out_h) + 0.5)
    sx = wt.a * cols + wt.b * rows + wt.c
    sy = wt.d * cols + wt.e * rows + wt.f
    from pyproj import Transformer
    e, n = Transformer.from_crs(src_crs, crs, always_xy=True).transform(sx.ravel(), sy.ravel())
    x, y = world.xy(e, n)
    v = data.ravel()
    keep = (x >= 0) & (y >= 0) & (x <= world.width) & (y <= world.height)
    if nodata is not None:
        keep &= v != nodata
    return x[keep], y[keep], v[keep]


