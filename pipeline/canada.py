"""Canada as one hex map: the national overview, written to web/data/canada/ in the same data contracts as BC.

  nation    Canada
  states    the 13 provinces and territories
  counties  the 293 census divisions
  cities    the 152 census metropolitan areas and census agglomerations (2021), one hex each

Hexes have a radius of 25 km, so one map unit is one km (the frontend's art is tuned for radius 25): about 17,000
hexes, 6,000 of them Canadian land. The projection is NAD83 / Canada Atlas Lambert (EPSG:3978).

Boundaries: Natural Earth 1:10m for land, coast and neighbours; Statistics Canada's census divisions (2016 digital
boundary file from NRCan's mirror; the 293 divisions and their codes did not change in 2021) assign land hexes to a
division, and its province makes the hex's "state". Census metropolitan area polygons (2016) give each city's
footprint; its hex is the biggest Natural Earth populated place inside it.

Run: uv run python canada.py   (needs raw/canada/, see CA_FILES)
"""

from __future__ import annotations

import copy
import json
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import reproject
from pyproj import Transformer
from shapely.geometry import box

import people
import sources as S
import world as bcworld
from common import OUT, RAW, World, clean
from hexgrid import HexGrid
from raster import Fine, majority, raster_points

CRS = "EPSG:3978"  # NAD83 / Canada Atlas Lambert
R_KM = 25.0
K = 25.0 / R_KM  # map units per km (1: a map unit is a km, as in usaciv)
MARGIN_KM = 150.0
FINE_M = 1000.0
OUT_CA = OUT / "canada"
CA = RAW / "canada"
NRCAN = "https://ftp.maps.canada.ca/pub/statcan_statcan/Census_Recensement/"
CA_FILES = {
    "cd": (NRCAN + "census-division-2016_division-recensement-2016/census_division_2016_en.gdb.zip", CA / "census_division_2016_en.gdb.zip"),
    "cma": (NRCAN + "census_metropolitan_area/census_metropolitan_area_en.gdb.zip", CA / "census_metropolitan_area_en.gdb.zip"),
    "etopo60": ("https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO2022/data/60s/60s_surface_elev_gtif/ETOPO_2022_v1_60s_N90W180_surface.tif", CA / "etopo60.tif"),
    "places": ("https://naciscdn.org/naturalearth/10m/cultural/ne_10m_populated_places.zip", RAW / "ne" / "ne_10m_populated_places.zip"),
}

PROVINCES = [  # PRUID, abbreviation, Natural Earth iso_3166_2
    ("10", "NL", "CA-NL"), ("11", "PE", "CA-PE"), ("12", "NS", "CA-NS"), ("13", "NB", "CA-NB"), ("24", "QC", "CA-QC"),
    ("35", "ON", "CA-ON"), ("46", "MB", "CA-MB"), ("47", "SK", "CA-SK"), ("48", "AB", "CA-AB"), ("59", "BC", "CA-BC"),
    ("60", "YT", "CA-YT"), ("61", "NT", "CA-NT"), ("62", "NU", "CA-NU"),
]
PR_NAME = {"10": "Newfoundland and Labrador", "11": "Prince Edward Island", "12": "Nova Scotia", "13": "New Brunswick",
           "24": "Quebec", "35": "Ontario", "46": "Manitoba", "47": "Saskatchewan", "48": "Alberta", "59": "British Columbia",
           "60": "Yukon", "61": "Northwest Territories", "62": "Nunavut"}

# Town centres (lon, lat) of the CMAs/CAs that neither the 2016 polygons nor Natural Earth's places cover.
TOWN_LONLAT = {"910": (-117.711, 49.096), "936": (-123.818, 48.995), "467": (-74.283, 46.050), "563": (-79.883, 44.317)}

LAKE_SHARE = 0.35  # a hex that is not mostly land is a lake when at least this much of it is lake
# Relief thresholds for 25 km hexes on ~1.8 km elevation samples.
HILLS_STD, MOUNTAINS_STD, MOUNTAINS_MEAN, PEAKS_MEAN, PEAKS_MAX = 90.0, 260.0, 1300.0, 1900.0, 3000.0


def to_map(v):
    return np.asarray(v, dtype=float) * K


def write(name, obj):
    OUT_CA.mkdir(parents=True, exist_ok=True)
    p = OUT_CA / f"{name}.json"
    p.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
    print(f"  wrote {p.relative_to(RAW.parent)} ({p.stat().st_size / 1e3:.0f} kB)")


def download():
    from download import fetch
    for key, (url, dest) in CA_FILES.items():
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            print(f"download {key}")
            fetch(url, dest)


def sdmx_all(key) -> pd.DataFrame:
    """Census Profile SDMX CSV → wide table for every geography in it, indexed by ALT_GEO_CODE."""
    df = pd.read_csv(S.path(key), dtype={"ALT_GEO_CODE": str}, low_memory=False)
    inv = {v: k for k, v in S.CHAR.items()}
    df = df[df["CHARACTERISTIC"].isin(inv.keys())]
    w = df.pivot_table(index="ALT_GEO_CODE", columns="CHARACTERISTIC", values="OBS_VALUE", aggfunc="first")
    w.columns = [inv[c] for c in w.columns]
    return w


def edge_bbox_ll(world: World):
    """lon/lat box around the map rectangle (its edges, sampled: the projection bends them)."""
    t = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
    xs = np.linspace(0, world.width, 60)
    ys = np.linspace(0, world.height, 60)
    px = np.concatenate([xs, xs, np.zeros(60), np.full(60, world.width)])
    py = np.concatenate([np.zeros(60), np.full(60, world.height), ys, ys])
    e, n = world.en(px, py)
    lon, lat = t.transform(e, n)
    return float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max())


def land_polygons(world: World):
    """Natural Earth admin-1 inside the map: (Canadian provinces with a state index, foreign land)."""
    ne = gpd.read_file(S.path("ne_admin1"))
    ne = ne.cx[-180:-10, 20:90].to_crs(CRS)
    e0, n1 = world.en(0, 0)
    e1, n0 = world.en(world.width, world.height)
    ne = ne[ne.intersects(box(float(e0), float(n0), float(e1), float(n1)))]
    pr_idx = {iso: k for k, (_, _, iso) in enumerate(PROVINCES)}
    ca = ne[ne["iso_3166_2"].isin(pr_idx)].copy()
    ca["state"] = ca["iso_3166_2"].map(pr_idx)
    foreign = ne[~ne["iso_3166_2"].isin(pr_idx)]
    return ca, foreign


def rivers(world: World, elev_at):
    frames = []
    for key, max_rank in (("ne_rivers", 6), ("ne_rivers_na", 7)):
        g = gpd.read_file(S.path(key))
        if "featurecla" in g.columns:
            g = g[~g["featurecla"].astype(str).str.contains("Lake", case=False)]
        frames.append(g[g["scalerank"] <= max_rank][["name", "scalerank", "geometry"]].to_crs(CRS))
    g = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs=CRS)
    e0, n1 = world.en(0, 0)
    e1, n0 = world.en(world.width, world.height)
    g = g.clip(box(float(e0), float(n0), float(e1), float(n1)))
    out = []
    for name, rank, geom in zip(g["name"], g["scalerank"], g.geometry):
        if geom is None or geom.is_empty:
            continue
        geom = geom.simplify(2000)
        for ln in getattr(geom, "geoms", [geom]):
            if ln.geom_type != "LineString" or ln.length < 80_000:
                continue
            x, y = world.xy(*np.asarray(ln.coords)[:, :2].T)
            if elev_at(x[0], y[0]) < elev_at(x[-1], y[-1]):
                x, y = x[::-1], y[::-1]
            out.append({"name": name if isinstance(name, str) else "", "rank": int(rank),
                        "pts": np.column_stack([to_map(x), to_map(y)]).round(1).ravel().tolist()})
    out.sort(key=lambda r: (r["rank"], r["name"]))
    return out


def elevation_samples(world: World, res_m=2000.0):
    """ETOPO 60″ averaged onto a res_m grid over the map: (x_km, y_km, elevation m) at the grid's pixel centres."""
    w, h = int(np.ceil(world.width * 1000 / res_m)), int(np.ceil(world.height * 1000 / res_m))
    dst = np.full((h, w), np.nan, dtype=np.float32)
    with rasterio.open(CA_FILES["etopo60"][1]) as src:
        reproject(rasterio.band(src, 1), dst, dst_transform=from_origin(world.x_offset_m, world.y_offset_m, res_m, res_m),
                  dst_crs=CRS, resampling=Resampling.average, dst_nodata=np.nan)
    xs = (np.arange(w) + 0.5) * res_m / 1000
    ys = (np.arange(h) + 0.5) * res_m / 1000
    X, Y = np.meshgrid(xs, ys)
    ok = np.isfinite(dst)
    return X[ok], Y[ok], dst[ok].astype(np.float64)


def build_world():
    ca, foreign = None, None
    # map rectangle: Canada's land plus a margin
    ne = gpd.read_file(S.path("ne_admin1"))
    ca_all = ne[ne["iso_3166_2"].isin([p[2] for p in PROVINCES])].to_crs(CRS)
    minx, miny, maxx, maxy = ca_all.total_bounds
    m = MARGIN_KM * 1000
    world = World(minx - m, maxy + m, (maxx - minx + 2 * m) / 1000, (maxy - miny + 2 * m) / 1000)
    grid = HexGrid(world.width, world.height, radius_km=R_KM)
    n = grid.size
    print(f"canada: {world.width:.0f} × {world.height:.0f} km, {grid.cols}×{grid.rows} = {n:,} hexes of radius {R_KM:g} km")
    ca, foreign = land_polygons(world)

    fine = Fine(world, res=FINE_M)
    # owner raster: 0 sea, 1 foreign land, 2+k Canadian province k
    owner_r = fine.rasterize([(g, 1) for g in foreign.geometry] + [(g, 2 + int(s)) for g, s in zip(ca.geometry, ca["state"])], np.uint8)
    lakes = pd.concat([gpd.read_file(S.path(k))[["geometry"]] for k in ("ne_lakes", "ne_lakes_na")], ignore_index=True)
    lakes = gpd.GeoDataFrame(lakes, geometry="geometry", crs="EPSG:4326").cx[-180:-10, 20:90].to_crs(CRS)
    lake_r = fine.rasterize(((g, 1) for g in lakes.geometry if g is not None), np.uint8)
    cds = gpd.read_file(f"zip://{CA_FILES['cd'][1]}").to_crs(CRS).sort_values("CDUID").reset_index(drop=True)
    cd_r = fine.rasterize(((g, i) for i, g in enumerate(cds.geometry)), np.int16, fill=-1)

    cid = fine.cells(grid)
    valid = cid >= 0
    flat = cid[valid]
    tot = np.bincount(flat, minlength=n).astype(np.float64)
    is_lake_px = lake_r[valid] > 0
    is_land_px = (owner_r[valid] > 0) & ~is_lake_px
    land_frac = np.bincount(flat, weights=is_land_px, minlength=n) / np.maximum(tot, 1)
    lake_frac = np.bincount(flat, weights=is_lake_px, minlength=n) / np.maximum(tot, 1)
    land_owner = np.where((owner_r > 0) & (lake_r == 0), owner_r, 0).astype(np.int32)
    own_major, _ = majority(cid, land_owner, n, 0)
    cd_land = np.where((owner_r >= 2) & (lake_r == 0), cd_r, -1).astype(np.int32)
    cd, _ = majority(cid, cd_land, n, -1)

    print("canada: elevation")
    ex, ey, ev = elevation_samples(world)
    ec = grid.cell_at(ex, ey)
    px = np.clip((ex * 1000 / fine.res).astype(int), 0, fine.w - 1)
    py = np.clip((ey * 1000 / fine.res).astype(int), 0, fine.h - 1)
    s_land = (owner_r[py, px] > 0) & (lake_r[py, px] == 0)
    ok = ec >= 0
    lm = ok & s_land
    cnt_l = np.bincount(ec[lm], minlength=n)
    sum_l = np.bincount(ec[lm], weights=ev[lm], minlength=n)
    sq_l = np.bincount(ec[lm], weights=ev[lm] ** 2, minlength=n)
    mean_l = np.where(cnt_l > 0, sum_l / np.maximum(cnt_l, 1), 0.0)
    std_l = np.sqrt(np.maximum(sq_l / np.maximum(cnt_l, 1) - mean_l ** 2, 0.0))
    max_l = np.full(n, -1e9)
    np.maximum.at(max_l, ec[lm], ev[lm])
    max_l = np.where(cnt_l > 0, max_l, 0.0)
    sm = ok & ~s_land
    cnt_s = np.bincount(ec[sm], minlength=n)
    depth = np.where(cnt_s > 0, np.bincount(ec[sm], weights=ev[sm], minlength=n) / np.maximum(cnt_s, 1), -4000.0)

    # --- water -----------------------------------------------------------------------------------------------------
    is_land = (land_frac >= 0.5) & (own_major > 0)
    is_lake = ~is_land & (lake_frac >= LAKE_SHARE) & (lake_frac >= 1 - land_frac - lake_frac)
    water = np.where(is_land, 0, np.where(is_lake, 3, 1)).astype(np.int8)
    sea = water == 1
    water[sea & (grid.any_neighbour(is_land) | (depth > -200))] = 2
    elev = np.where(is_land, mean_l, np.minimum(depth, 0.0))
    elev_max = np.where(is_land, max_l, 0.0)

    # --- owner (province), county (census division) -------------------------------------------------------------------
    ca_land = is_land & (own_major >= 2)
    missing = ca_land & (cd < 0)
    if missing.any():  # islets with no division pixels take the nearest division
        have = np.nonzero(ca_land & (cd >= 0))[0]
        for i in np.nonzero(missing)[0]:
            cd[i] = cd[have[np.argmin((grid.cx[have] - grid.cx[i]) ** 2 + (grid.cy[have] - grid.cy[i]) ** 2)]]
    pr_index = {p[0]: k for k, p in enumerate(PROVINCES)}
    cd_state = np.array([pr_index[str(u)] for u in cds["PRUID"]])
    owner = np.full(n, -1, dtype=np.int64)
    owner[is_land & (own_major == 1)] = -2
    owner[ca_land] = cd_state[cd[ca_land]]
    county = np.where(ca_land, cd, -1)

    # --- relief ------------------------------------------------------------------------------------------------------
    relief = np.zeros(n, dtype=np.int8)
    relief[is_land & (std_l >= HILLS_STD)] = 1
    relief[is_land & ((std_l >= MOUNTAINS_STD) | ((mean_l >= MOUNTAINS_MEAN) & (std_l >= HILLS_STD)))] = 2
    relief[is_land & ((mean_l >= PEAKS_MEAN) | ((relief == 2) & (max_l >= PEAKS_MAX)))] = 3

    # --- land cover ----------------------------------------------------------------------------------------------------
    print("canada: land cover")
    lx, ly, lc = raster_points(str(S.path("landcover")), world, edge_bbox_ll(world), 2000, crs=CRS)
    lc = lc.astype(np.int64)
    lcc = grid.cell_at(lx, ly)
    mm = (lcc >= 0) & (lc >= 1) & (lc <= 19) & (lc != 18)
    hist = np.bincount(lcc[mm] * 20 + lc[mm], minlength=n * 20).reshape(n, 20).astype(np.float64)
    total = hist.sum(axis=1)
    share = lambda classes: hist[:, list(classes)].sum(axis=1) / np.maximum(total, 1)
    W = bcworld
    forest = share(W.FOREST_DECID + W.FOREST_EVERGREEN + W.FOREST_MIXED)
    group_ids = [2] + list(W.GROUPS)
    best = np.array(group_ids)[np.argmax(np.column_stack([forest] + [share(W.GROUPS[g]) for g in W.GROUPS]), axis=1)]
    ftype = np.array([1, 2, 3])[np.argmax(np.column_stack([share(W.FOREST_DECID), share(W.FOREST_EVERGREEN), share(W.FOREST_MIXED)]), axis=1)]
    cover = np.where(best == 2, ftype, best)
    cover = np.where(share(W.URBAN) >= 0.30, 9, cover)
    cover = np.where(is_land & (total > 0), cover, 0).astype(np.int8)
    # Canada's land cover stops at its borders: foreign land gets a plausible cover
    t = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
    _, lat = t.transform(*world.en(grid.cx, grid.cy))
    blank = is_land & (total == 0)
    green = blank & (lat >= 59.5) & (grid.cx > 0.55 * world.width)  # Greenland
    cover[green] = np.where(grid.any_neighbour(~is_land)[green], 10, 11)
    rest = blank & ~green
    cover[rest] = np.select([mean_l[rest] >= 2000, lat[rest] >= 60, (std_l[rest] < HILLS_STD) & (lat[rest] < 49.5)], [10, 2, 7], 3)
    pct = lambda v: np.where(ca_land & (total > 0), np.round(v * 100), 0).astype(int).tolist()
    pcts = {"forest": pct(forest), "crop": pct(share((15,))), "pasture": [0] * n, "grass": pct(share((10, 12))),
            "shrub": pct(share((8, 11))), "wetland": pct(share((14,))), "developed": pct(share(W.URBAN))}

    def elev_at(x, y):
        c = int(grid.cell_at(np.array([x]), np.array([y]))[0])
        return elev[c] if c >= 0 else 0.0

    rv = rivers(world, elev_at)

    tables = copy.deepcopy(W.TABLES)
    tables["water"][0]["rule"] = "At least half of the hex (1 km pixels) is land (Natural Earth 1:10m)."
    tables["water"][3]["rule"] = f"Not mostly land, and at least {LAKE_SHARE:.0%} of the hex is a Natural Earth lake."
    tables["relief"] = [
        {"id": 0, "name": "Flat", "rule": f"Elevation standard deviation inside the hex under {HILLS_STD:.0f} m."},
        {"id": 1, "name": "Hills", "rule": f"Elevation standard deviation ≥ {HILLS_STD:.0f} m."},
        {"id": 2, "name": "Mountains", "rule": f"Elevation standard deviation ≥ {MOUNTAINS_STD:.0f} m, or mean elevation ≥ {MOUNTAINS_MEAN:,.0f} m with hills."},
        {"id": 3, "name": "Peaks", "rule": f"Mean elevation ≥ {PEAKS_MEAN:,.0f} m, or a mountain hex whose highest sample reaches {PEAKS_MAX:,.0f} m."},
    ]
    for row in tables["cover"]:
        row["rule"] = row["rule"].replace("Interior bunchgrass range, alpine meadow", "the Prairies, alpine and Arctic meadow").replace(
            "Fraser Valley, Okanagan, Peace River", "the Prairies, southern Ontario and Quebec")

    states = [{"fips": u, "abbr": a, "name": PR_NAME[u]} for u, a, _ in PROVINCES]
    counties = [{"geoid": str(u), "name": str(nm)} for u, nm in zip(cds["CDUID"], cds["CDNAME"])]
    out = {
        "version": 2, "grid": {"radius": 25.0, "cols": grid.cols, "rows": grid.rows},
        "width": round(float(to_map(world.width)), 1), "height": round(float(to_map(world.height)), 1),
        "margin": round(float(to_map(MARGIN_KM)), 1), "units_per_km": K,
        "projection": {"crs": CRS, "x_offset_m": float(world.x_offset_m), "y_offset_m": float(world.y_offset_m)},
        "owner": owner.tolist(), "county": county.astype(int).tolist(),
        "elev": np.round(elev).astype(int).tolist(), "elev_max": np.round(elev_max).astype(int).tolist(),
        "water": water.astype(int).tolist(), "relief": relief.astype(int).tolist(), "cover": cover.astype(int).tolist(),
        "pct": pcts, "tables": tables, "states": states, "counties": counties, "rivers": rv,
    }
    write("world", out)
    print(f"canada: land {int(is_land.sum()):,} (Canada {int(ca_land.sum()):,}), lakes {int(is_lake.sum())}, "
          f"relief {np.bincount(relief[ca_land], minlength=4).tolist()}, cover {np.bincount(cover[ca_land], minlength=12).tolist()}, {len(rv)} rivers")
    return {"world": world, "grid": grid, "owner": owner, "county": county, "ca_land": ca_land, "cover": cover, "pcts": pcts, "cds": cds}


# --- people ----------------------------------------------------------------------------------------------------------

def gdp_figures():
    df = people.statcan_zip("gdp_cma")
    year = int(df["REF_DATE"].max())
    d = df[df["REF_DATE"] == year]
    dg = d["DGUID"].fillna("").astype(str)  # pandas 3 keeps NaN in str columns
    v = d["VALUE"].astype(float) * 1e6
    canada = float(v[dg.str.contains("A0000")].iloc[0])
    prov = {g[-2:]: float(x) for g, x in zip(dg, v) if "A0002" in g}
    cma: dict[str, float] = {}
    for g, x in zip(dg, v):
        if "S0503" in g:
            cma[g[-3:]] = float(x)
        elif "S0505" in g:  # a part of a CMA that straddles a provincial border (Ottawa–Gatineau)
            cma[g[-3:]] = cma.get(g[-3:], 0.0) + float(x)
    rest = {}
    for geo, x in zip(d["GEO"], v):
        m = re.match(r"Non-census metropolitan areas, (.+)$", str(geo))
        if m:
            pr = next((u for u, nm in PR_NAME.items() if nm == m.group(1)), None)
            if pr:
                rest[pr] = float(x)
    return year, canada, prov, cma, rest


def cma_names():
    df = people.statcan_zip("pop_cma")
    d = df[df["DGUID"].astype(str).str.contains("S050[34]")][["GEO", "DGUID"]].drop_duplicates("DGUID")
    out = {}
    for geo, dg in zip(d["GEO"], d["DGUID"].astype(str)):
        m = re.match(r"(.+?) \((CMA|CA)\), (.+)$", str(geo))
        if m:
            out[dg[-3:]] = (m.group(1).replace(" - ", "–"), m.group(2), m.group(3))
    return out


def build_people(wd):
    world, grid, owner, county, ca_land = wd["world"], wd["grid"], wd["owner"], wd["county"], wd["ca_land"]
    cds = wd["cds"]
    p_pr, p_cd, p_cma = sdmx_all("profile_pr"), sdmx_all("profile_cd"), sdmx_all("profile_cma")
    gdp_year, gdp_ca, gdp_pr, gdp_cma, gdp_rest = gdp_figures()
    names = cma_names()
    abbr = {u: a for u, a, _ in PROVINCES}
    prov_of_abbr = {a: u for u, a, _ in PROVINCES}

    raw_cma = pd.read_csv(S.path("profile_cma"), dtype=str, usecols=["ALT_GEO_CODE", "GEO_LEVEL", "PROV_TERR"]).drop_duplicates("ALT_GEO_CODE")
    raw_cma = raw_cma[raw_cma["GEO_LEVEL"].isin(["6", "7"])]
    provs_of = {u: pt.split("_") for u, pt in zip(raw_cma["ALT_GEO_CODE"], raw_cma["PROV_TERR"])}

    # GDP: CMAs from the table; CAs share their province's non-CMA GDP by labour force; divisions likewise by province
    lf = lambda tab, u: people.num(tab["lf"].get(u)) or 0.0
    ca_lf_by_pr: dict[str, float] = {}
    for u, prs in provs_of.items():
        if u not in gdp_cma:
            ca_lf_by_pr[prs[0]] = ca_lf_by_pr.get(prs[0], 0.0) + lf(p_cma, u)
    noncma_lf = {pr: lf(p_pr, pr) - sum(lf(p_cma, u) for u, prs in provs_of.items() if u in gdp_cma and prs[0] == pr) for pr in PR_NAME}
    city_gdp = {}
    for u, prs in provs_of.items():
        pr = prs[0]
        city_gdp[u] = gdp_cma[u] if u in gdp_cma else (gdp_rest.get(pr, gdp_pr.get(pr, 0.0)) * lf(p_cma, u) / noncma_lf[pr] if noncma_lf.get(pr) else None)

    # city points: the biggest Natural Earth place inside the CMA's polygon
    cma_poly = gpd.read_file(f"zip://{CA_FILES['cma'][1]}").to_crs(CRS).dissolve("CMAUID").reset_index()
    pl = gpd.read_file(f"zip://{CA_FILES['places'][1]}")
    pl = pl[pl["ADM0_A3"] == "CAN"].to_crs(CRS)
    j = gpd.sjoin(pl[["NAME", "POP_MAX", "geometry"]], cma_poly[["CMAUID", "geometry"]], predicate="within")
    top = j.sort_values("POP_MAX", ascending=False).drop_duplicates("CMAUID").set_index("CMAUID")
    poly_of = dict(zip(cma_poly["CMAUID"], cma_poly.geometry))

    hex_pts = gpd.GeoDataFrame({"cell": np.nonzero(ca_land)[0]}, geometry=gpd.points_from_xy(*world.en(grid.cx[ca_land], grid.cy[ca_land])), crs=CRS)
    in_cma = gpd.sjoin(hex_pts, cma_poly[["CMAUID", "geometry"]], predicate="within")
    cells_of = in_cma.groupby("CMAUID")["cell"].apply(list).to_dict()

    order = sorted(provs_of, key=lambda u: -(people.num(p_cma["pop2021"].get(u)) or 0))
    land = np.nonzero(ca_land)[0]
    cities, taken, dropped = [], set(), []
    for u in order:
        nm, kind, prov_txt = names.get(u, (None, None, None))
        if nm is None:
            dropped.append(u)
            continue
        if u in TOWN_LONLAT:
            from shapely.geometry import Point
            pt = Point(*Transformer.from_crs("EPSG:4326", CRS, always_xy=True).transform(*TOWN_LONLAT[u]))
        elif u in top.index:
            pt = top.loc[u].geometry
        elif u in poly_of:
            pt = poly_of[u].representative_point()
        else:
            cand = pl[pl["NAME"].str.lower() == nm.split("–")[0].lower()]
            if not len(cand):
                dropped.append(nm)
                continue
            pt = cand.sort_values("POP_MAX", ascending=False).geometry.iloc[0]
        x, y = (float(v) for v in world.xy(pt.x, pt.y))
        d = (grid.cx[land] - x) ** 2 + (grid.cy[land] - y) ** 2
        near = np.argsort(d)[:19]
        cell = next((int(land[k]) for k in near if int(land[k]) not in taken and d[k] <= (2.2 * grid.r * 1.74) ** 2), None)
        if cell is None:
            dropped.append(nm)
            continue
        taken.add(cell)
        f = people.econ(p_cma.loc[u], city_gdp.get(u))
        f["gdp_year"] = gdp_year
        f["gdp_estimated"] = None if u in gdp_cma else ["all"]
        prs = provs_of[u]
        fp = sorted(set(int(c) for c in cells_of.get(u, [])) | {cell})
        full = f"{nm}, {'Census metropolitan area' if kind == 'CMA' else 'Census agglomeration'} · {prov_txt}"
        cities.append({"id": u, "name": nm, "full": full, "states": [abbr[p] for p in prs if p in abbr], "metro": kind == "CMA",
                       "capital": u == "505", "x": round(float(to_map(x)), 1), "y": round(float(to_map(y)), 1), "cell": cell,
                       **f, "counties": [str(cds["CDUID"].iloc[int(county[cell])])] if county[cell] >= 0 else [],
                       "footprint": fp, "pop_series": None, "ranks": {}, "peers": [], "kind": kind, "metro_area": None})
    cities.sort(key=lambda c: -(c["population"] or 0))
    people.rank_all(cities, {"population": lambda c: c["population"], "gdp": lambda c: c["gdp"],
                             "gdp_per_capita": lambda c: c["gdp"] / c["population"] if c["gdp"] and c["population"] else None,
                             "growth": lambda c: c["growth"], **{k: (lambda c, k=k: c["yields"][k]) for k in ("food", "production", "gold", "science", "culture")}})
    for c in cities:
        others = sorted((o for o in cities if o is not c), key=lambda o: abs(np.log((o["population"] or 1) / (c["population"] or 1))))
        c["peers"] = [o["id"] for o in others[:5]]
    print(f"canada: {len(cities)} cities; dropped {dropped or 'none'}")

    # provinces ("states")
    pct_keys = ["forest", "crop", "pasture", "grass", "shrub", "wetland", "developed"]
    states = []
    for si, (u, a, _) in enumerate(PROVINCES):
        f = people.econ(p_pr.loc[u], gdp_pr.get(u))
        f["gdp_year"] = gdp_year
        cells = np.nonzero(owner == si)[0]
        label, landshare = None, None
        if len(cells):
            label = {"x": round(float(to_map(grid.cx[cells].mean())), 1), "y": round(float(to_map(grid.cy[cells].mean())), 1), "angle": 0.0,
                     "size": round(float(np.clip(2.4 * np.sqrt(len(cells)), 14, 80)), 1)}
            covered = cells[wd["cover"][cells] > 0]
            if len(covered):
                landshare = {k: round(float(np.mean(np.array(wd["pcts"][k])[covered])) / 100, 3) for k in pct_keys}
        states.append({"fips": u, "abbr": a, "name": PR_NAME[u], **f, "ranks": {}, "label": label, "land": landshare, "energy": None})
    people.rank_all(states, {k: (lambda s, k=k: s["yields"][k]) for k in ("food", "production", "gold", "science", "culture")})

    nation = people.econ(p_pr.loc["01"], gdp_ca)
    nation["gdp_year"] = gdp_year
    yields = copy.deepcopy(people.YIELDS)
    for y in yields:
        if y["key"] == "gold":
            y["description"] = ("Gross domestic product per year in current Canadian dollars (Statistics Canada 36-10-0468). Published for Canada, the "
                                "provinces and territories and the census metropolitan areas; a census agglomeration's figure is its share of its "
                                "province's non-metropolitan GDP by labour force, and is marked as an estimate.")
    write("cities", cities)
    write("states", states)
    write("nation", {"vintage": "2021 Census", "year": people.YEAR, "gdp_vintage": f"Statistics Canada 36-10-0468, {gdp_year}",
                     "name": "Canada", "short": "Canada", "nation": nation, "yields": yields,
                     "industries": {k: label for k, _, label in S.NAICS}})
    print(f"canada: population {nation['population']:,}; {len(states)} provinces and territories")
    return p_cd


# --- lenses ----------------------------------------------------------------------------------------------------------

def build_lenses(wd, p_cd):
    grid, county, ca_land, cds = wd["grid"], wd["county"], wd["ca_land"], wd["cds"]
    uids = [str(u) for u in cds["CDUID"]]
    g = lambda k, u: people.num(p_cd[k].get(u)) if k in p_cd.columns else None

    def per_cd(fn):
        vals = [fn(u) for u in uids]
        return [clean(vals[int(county[c])]) if ca_land[c] and county[c] >= 0 else None for c in range(grid.size)]

    def domain(vals, log):
        have = np.array([v for v in vals if v is not None and (v > 0 or not log)], dtype=float)
        lo, hi = np.percentile(have, [2, 98])
        return [float(f"{lo:.3g}"), float(f"{max(hi, lo + 1e-6):.3g}")]

    ratio = lambda a, b: (lambda u: (g(a, u) / g(b, u)) if g(a, u) is not None and g(b, u) else None)
    tail = (" Each hex takes the figure of the census division that covers most of it. Colours span the 2nd–98th percentile of "
            "hexes; values beyond are drawn at the end colours.")
    spec = [
        ("density", "people", "Population", "l-people", "👥", "people / km²", "float", "log", "neutral",
         ["#1b1035", "#4b2377", "#9a3b8a", "#e0645e", "#f9b24a", "#fff3a8"], lambda u: (g("pop2021", u) / g("land_km2", u)) if g("pop2021", u) and g("land_km2", u) else None,
         "Residents per km² of land in the census division (2021 Census)."),
        ("income", "prosperity", "Income", "l-income", "💵", "median household income, $", "usd", "linear", "good",
         ["#3a1c0b", "#7a4413", "#b8781f", "#e3b23c", "#f6e27f", "#fffbe0"], lambda u: g("median_hh_income", u),
         "Median total income of households in 2020 (2021 Census)."),
        ("home", "prosperity", "Home value", "l-home", "🏠", "average home value, $", "usd", "log", "neutral",
         ["#0b2a2e", "#165a5c", "#2f8f83", "#7cc29a", "#d4ecb0", "#ffffe0"], lambda u: g("dwelling_avg", u),
         "Average value of owner-occupied dwellings (2021 Census)."),
        ("age", "people", "Median age", "l-age", "🎂", "years", "years", "linear", "neutral",
         ["#0e2a47", "#1f5f8b", "#4a9bc0", "#9fd0d9", "#f2e6c9", "#f6b26b"], lambda u: g("median_age", u),
         "Median age of residents (2021 Census)."),
        ("foreign_born", "people", "Immigrants", "l-foreign-born", "🌍", "share of residents", "pct", "linear", "neutral",
         ["#14213d", "#28427a", "#4f6fb3", "#8fa8dc", "#cfdcf3", "#ffffff"], ratio("imm", "imm_total"),
         "Share of residents who are or have been immigrants (2021 Census)."),
        ("indigenous", "people", "Indigenous", "l-people", "🪶", "share of residents", "pct", "log", "neutral",
         ["#2a1a0f", "#5e3a1c", "#9a6a35", "#cf9f5f", "#ecd29b", "#fff6dd"], ratio("indig", "indig_total"),
         "Share of residents with an Indigenous identity (2021 Census)."),
        ("bachelors", "knowledge", "Degrees", "l-degrees", "🎓", "share of 25–64 with a bachelor's or higher", "pct", "linear", "good",
         ["#1a1033", "#3b2370", "#6a45a8", "#a07fd0", "#d4c3ef", "#ffffff"], ratio("edu2564_bach", "edu2564_total"),
         "Share of people aged 25 to 64 with a bachelor's degree or higher (2021 Census)."),
        ("homeownership", "prosperity", "Home ownership", "l-homeownership", "🔑", "share of households that own", "pct", "linear", "neutral",
         ["#1d2b1a", "#35552e", "#5c8a4a", "#93bd75", "#cfe3b4", "#fbfff0"], ratio("owner", "tenure_total"),
         "Share of private households that own their dwelling (2021 Census)."),
    ]
    lenses = []
    for lid, group, name, icon, emoji, unit, fmt, scale, hi, ramp, fn, desc in spec:
        vals = per_cd(fn)
        lenses.append({"id": lid, "group": group, "name": name, "icon": icon, "emoji": emoji, "unit": unit, "format": fmt, "scale": scale,
                       "domain": domain(vals, scale == "log"), "ramp": ramp, "higher_is": hi, "source": "census_profile",
                       "description": desc + tail, "values": vals})
    pf = wd["pcts"]
    for lid, name, icon, emoji, key, ramp, desc in [
        ("forest", "Forest", "l-forest", "🌲", "forest", ["#f4f1de", "#c9d7a4", "#8fb26b", "#4f8a3c", "#24572a", "#0d2e17"], "Share of the hex covered by forest (2020 Land Cover of Canada)."),
        ("farmland", "Farmland", "l-farmland", "🚜", "crop", ["#f7f4ea", "#efe1a8", "#dcc35c", "#b99a2e", "#7d6418", "#3f3108"], "Share of the hex in cropland (2020 Land Cover of Canada)."),
    ]:
        vals = [pf[key][c] / 100 if ca_land[c] else None for c in range(grid.size)]
        lenses.append({"id": lid, "group": "land", "name": name, "icon": icon, "emoji": emoji, "unit": "share of the hex", "format": "pct",
                       "scale": "linear", "domain": [0.0, 1.0], "ramp": ramp, "higher_is": "neutral", "source": "landcover",
                       "description": desc, "values": vals})
    groups = [{"id": "people", "name": "People"}, {"id": "prosperity", "name": "Prosperity"}, {"id": "knowledge", "name": "Knowledge"}, {"id": "land", "name": "Land"}]
    write("lenses", {"vintage": "2021 Census", "groups": groups, "lenses": lenses})


def build_sources():
    keep = {"census_profile", "gdp_cma", "pop_est", "landcover", "natural_earth"}
    out = [s for s in S.SOURCES if s["id"] in keep]
    for s in out:
        s["description"] = s["description"].replace("for BC, its census divisions, subdivisions, dissemination areas and CMAs/CAs",
                                                    "for Canada, its provinces and territories, census divisions and CMAs/CAs").replace(
            "Current-dollar GDP of BC's CMAs. GDP for CAs and regional districts is estimated from their share of the provincial labour force and flagged as an estimate.",
            "Current-dollar GDP of Canada, the provinces and territories and the CMAs. GDP for CAs is estimated from their share of their province's non-metropolitan labour force and flagged as an estimate.")
    out += [
        {"id": "census_boundaries", "title": "Census divisions and census metropolitan areas, digital boundary files (2016)", "publisher": "Statistics Canada, via Natural Resources Canada",
         "url": NRCAN, "license": "Statistics Canada Open Licence",
         "description": "Census division polygons that assign each land hex to a division and province (the 293 divisions and their codes are unchanged in 2021), and CMA/CA polygons for city footprints."},
        {"id": "etopo", "title": "ETOPO 2022 60 Arc-Second Global Relief Model", "publisher": "NOAA National Centers for Environmental Information",
         "url": "https://www.ncei.noaa.gov/products/etopo-global-relief-model", "license": "Public domain (U.S. Government work)",
         "description": "Land elevation and sea depth behind hex elevation, hills/mountains/peaks and the coast/ocean split."},
        {"id": "ne_places", "title": "Natural Earth 1:10m populated places", "publisher": "Natural Earth", "url": "https://www.naturalearthdata.com/",
         "license": "Public domain", "description": "The point that places each city: the most populous place inside its CMA or CA."},
    ]
    write("sources", out)


def build():
    download()
    wd = build_world()
    p_cd = build_people(wd)
    build_lenses(wd, p_cd)
    build_sources()


if __name__ == "__main__":
    build()
