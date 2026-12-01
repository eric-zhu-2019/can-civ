"""world.json in usaciv's data contract (docs/USACIV_DATA_CONTRACTS.md), for British Columbia.

usaciv's "states" are BC's 29 regional districts (census divisions) and its "counties" are BC's 751 census
subdivisions (municipalities, electoral areas, reserves). Neighbouring provinces and states are foreign land.

Method: every input becomes a fine raster or a set of point samples in BC Albers; each pixel or sample is assigned
to its hex, and per-hex statistics come from bincount.
"""

from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
from rasterio import features
from shapely.geometry import box, shape

from common import CRS, OUT, WORK, World, write_json
from hexgrid import HexGrid, K, R_KM, to_map
from raster import Fine, load_land, majority, raster_points, read_wfs
import sources as S

LL_BBOX = (-141.5, 46.0, -112.0, 61.5)
LAKE_SHARE = 0.28  # a hex is a lake when this much of it is lake (BC's big lakes are long and narrow)
# Relief thresholds for 8 km hexes (usaciv's are for 25 km hexes, where the same country has a larger spread).
HILLS_STD, MOUNTAINS_STD, MOUNTAINS_MEAN, PEAKS_MEAN, PEAKS_MAX = 70.0, 230.0, 1500.0, 1900.0, 2500.0

# Land Cover of Canada 2020 class → usaciv cover group
FOREST_DECID, FOREST_EVERGREEN, FOREST_MIXED = (5,), (1, 2), (6,)
GROUPS = {  # usaciv cover id → land-cover classes
    4: (8, 11),  # scrub: temperate shrubland, polar shrub-lichen-moss
    5: (10, 12),  # grassland: temperate grassland, polar grass-lichen-moss
    7: (15,),  # cropland (the Canadian classes do not separate pasture)
    8: (14,),  # wetland
    10: (16, 13),  # barren: rock and scree, barren-lichen-moss
    11: (19,),  # ice
}
URBAN = (17,)

TABLES = {
    "water": [
        {"id": 0, "name": "Land", "rule": "At least half of the hex (250 m pixels) is land: BC's 1:125,000 coastline, or a neighbouring province or state (Natural Earth)."},
        {"id": 1, "name": "Ocean", "color": "#1b4266", "rule": "Sea deeper than 200 m and not next to land."},
        {"id": 2, "name": "Coast", "color": "#2d6d97", "rule": "Sea next to a land hex, or shallower than 200 m (ETOPO 2022 mean)."},
        {"id": 3, "name": "Lake", "color": "#3a80b0", "rule": f"At least {LAKE_SHARE:.0%} of the hex is covered by a Freshwater Atlas lake of 1 km² or more (BC's big lakes are long and narrow, so a half-hex rule would lose most of them)."},
    ],
    "relief": [
        {"id": 0, "name": "Flat", "rule": f"Elevation standard deviation inside the hex under {HILLS_STD:.0f} m."},
        {"id": 1, "name": "Hills", "rule": f"Elevation standard deviation ≥ {HILLS_STD:.0f} m."},
        {"id": 2, "name": "Mountains", "rule": f"Elevation standard deviation ≥ {MOUNTAINS_STD:.0f} m, or mean elevation ≥ {MOUNTAINS_MEAN:,.0f} m with hills."},
        {"id": 3, "name": "Peaks", "rule": f"Mean elevation ≥ {PEAKS_MEAN:,.0f} m, or a mountain hex whose highest point reaches {PEAKS_MAX:,.0f} m (alpine)."},
    ],
    "cover": [
        {"id": 0, "key": "none", "name": "None", "rule": "Water, or no land-cover pixels."},
        {"id": 1, "key": "forest_deciduous", "name": "Deciduous forest", "color": "#4f7a35", "rule": "Forest is the largest group and broadleaf deciduous (class 5) its largest type."},
        {"id": 2, "key": "forest_evergreen", "name": "Conifer forest", "color": "#2f5a3a", "rule": "Forest is the largest group and needleleaf (classes 1, 2) its largest type."},
        {"id": 3, "key": "forest_mixed", "name": "Mixed forest", "color": "#43703f", "rule": "Forest is the largest group and mixed forest (class 6) its largest type."},
        {"id": 4, "key": "scrub", "name": "Shrubland", "color": "#c9b07a", "rule": "Shrubland (classes 8, 11) is the largest group: regrowth after logging and fire, dry valleys, subalpine shrub."},
        {"id": 5, "key": "grassland", "name": "Grassland", "color": "#a9b35a", "rule": "Grassland (classes 10, 12) is the largest group: Interior bunchgrass range, alpine meadow."},
        {"id": 6, "key": "pasture", "name": "Pasture", "color": "#8fb04e", "rule": "Not used: the Land Cover of Canada does not separate pasture from cropland."},
        {"id": 7, "key": "cropland", "name": "Cropland", "color": "#c9b458", "rule": "Cropland (class 15) is the largest group: Fraser Valley, Okanagan, Peace River."},
        {"id": 8, "key": "wetland", "name": "Wetland", "color": "#5f8f7a", "rule": "Wetland (class 14) is the largest group."},
        {"id": 9, "key": "urban", "name": "Urban", "color": "#a9a098", "rule": "Urban and built-up (class 17) is at least 30% of the hex's land."},
        {"id": 10, "key": "barren", "name": "Barren", "color": "#9c9488", "rule": "Barren land (classes 16, 13: rock, scree, lichen barrens) is the largest group."},
        {"id": 11, "key": "ice", "name": "Ice", "color": "#e8eef3", "rule": "Snow and ice (class 19) is the largest group."},
    ],
}


def district_abbr(names: list[str]) -> list[str]:
    """Short unique codes for the regional districts (usaciv shows state postal codes in places)."""
    out, used = [], set()
    for name in names:
        words = [w for w in name.replace("-", " ").split() if w.lower() not in ("of", "the", "and")]
        cands = ["".join(w[0] for w in words).upper()[:3] if len(words) > 1 else name[:3].upper()]
        cands += [(words[0][:2] + (words[1][0] if len(words) > 1 else words[0][2:3])).upper(), name[:4].upper()]
        abbr = next((c for c in cands if c not in used), None) or f"D{len(out)}"
        used.add(abbr)
        out.append(abbr)
    return out


def rivers(world: World, grid: HexGrid, elev_at):
    """Natural Earth river centrelines as flat [x0, y0, …] lists in map units, ordered source → mouth."""
    frames = []
    for key, max_rank in (("ne_rivers", 9), ("ne_rivers_na", 10)):
        g = gpd.read_file(S.path(key))
        if "featurecla" in g.columns:
            g = g[~g["featurecla"].astype(str).str.contains("Lake", case=False)]
        frames.append(g[g["scalerank"] <= max_rank][["name", "scalerank", "geometry"]])
    g = gpd.GeoDataFrame(np.concatenate([f.values for f in frames]), columns=["name", "scalerank", "geometry"], crs=frames[0].crs)
    g = gpd.GeoDataFrame(g, geometry="geometry", crs=frames[0].crs).to_crs(CRS)
    e0, n1 = world.en(0, 0)
    e1, n0 = world.en(world.width, world.height)
    g = g.clip(box(float(e0), float(n0), float(e1), float(n1)))
    out = []
    for name, rank, geom in zip(g["name"], g["scalerank"], g.geometry):
        if geom is None or geom.is_empty:
            continue
        for ln in getattr(geom.simplify(500), "geoms", [geom.simplify(500)]):
            if ln.geom_type != "LineString" or ln.length < 25_000:
                continue
            x, y = world.xy(*np.asarray(ln.coords)[:, :2].T)
            # the art tapers a river from its first point to its last: put the higher end first
            if elev_at(x[0], y[0]) < elev_at(x[-1], y[-1]):
                x, y = x[::-1], y[::-1]
            pts = np.column_stack([to_map(x), to_map(y)]).round(1).ravel().tolist()
            out.append({"name": name if isinstance(name, str) else "", "rank": int(rank), "pts": pts})
    out.sort(key=lambda r: (r["rank"], r["name"]))
    return out


def build():
    WORK.mkdir(parents=True, exist_ok=True)
    print("world: outlines")
    land, owners, bc = load_land()
    world = World.from_bc_bounds(*bc.total_bounds)
    world.save()
    grid = HexGrid(world.width, world.height)
    n = grid.size
    print(f"world: {world.width:.0f} × {world.height:.0f} km, {grid.cols}×{grid.rows} = {n:,} hexes of radius {R_KM:g} km")

    fine = Fine(world)
    owner_r = fine.rasterize(((g, int(o)) for g, o in zip(land.geometry, land.owner)), np.uint8)
    lakes = [shape(f["geometry"]) for f in json.loads(S.path("fwa_lakes").read_text())["features"]]
    lake_r = fine.rasterize(((g, 1) for g in lakes), np.uint8)
    cds = read_wfs("census_divisions").sort_values("CENSUS_DIVISION_ID").reset_index(drop=True)
    csds = read_wfs("census_subdivisions").sort_values("CENSUS_SUBDIVISION_ID").reset_index(drop=True)
    cd_r = fine.rasterize(((g, i) for i, g in enumerate(cds.geometry)), np.int16, fill=-1)
    csd_r = fine.rasterize(((g, i) for i, g in enumerate(csds.geometry)), np.int32, fill=-1)

    cid = fine.cells(grid)
    valid = cid >= 0
    flat = cid[valid]
    tot = np.bincount(flat, minlength=n).astype(np.float64)
    is_land_px = owner_r[valid] > 0
    land_px = np.bincount(flat, weights=is_land_px, minlength=n)
    lake_px = np.bincount(flat, weights=is_land_px & (lake_r[valid] > 0), minlength=n)
    land_frac = land_px / np.maximum(tot, 1)
    lake_frac = lake_px / np.maximum(tot, 1)
    own_major, _ = majority(cid, owner_r, n, 0)
    # districts and subdivisions are decided among land pixels only (their digital boundaries extend over the sea)
    cd_land = np.where(owner_r == 1, cd_r, -1).astype(np.int32)
    csd_land = np.where(owner_r == 1, csd_r, -1).astype(np.int32)
    cd, _ = majority(cid, cd_land, n, -1)
    csd, _ = majority(cid, csd_land, n, -1)

    print("world: elevation")
    ex, ey, ev = raster_points(S.path("etopo"), world, LL_BBOX, 450)
    ev = ev.astype(np.float64)
    ec = grid.cell_at(ex, ey)
    # is each elevation sample on land? look it up in the fine owner raster
    px = np.clip((ex * 1000 / fine.res).astype(int), 0, fine.w - 1)
    py = np.clip((ey * 1000 / fine.res).astype(int), 0, fine.h - 1)
    s_land = owner_r[py, px] > 0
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
    sm = ok & (ev < 0)
    cnt_s = np.bincount(ec[sm], minlength=n)
    depth = np.where(cnt_s > 0, np.bincount(ec[sm], weights=ev[sm], minlength=n) / np.maximum(cnt_s, 1), -4000.0)

    # --- water ---------------------------------------------------------------------------------------------------
    is_land = (land_frac >= 0.5) & (own_major > 0)
    is_lake = is_land & (lake_frac >= LAKE_SHARE)
    is_land &= ~is_lake
    water = np.where(is_land, 0, np.where(is_lake, 3, 1)).astype(np.int8)
    sea = water == 1
    water[sea & (grid.any_neighbour(is_land) | (depth > -200))] = 2
    elev = np.where(is_land, mean_l, np.where(is_lake, np.minimum(mean_l, 0.0), np.minimum(depth, 0.0)))
    elev_max = np.where(is_land, max_l, 0.0)

    # --- owner, county --------------------------------------------------------------------------------------------
    owner = np.full(n, -1, dtype=np.int64)
    bc_land = is_land & (own_major == 1)
    owner[is_land & (own_major >= 2)] = -2
    # a BC land hex with no district pixels (tiny islets) takes the nearest district
    missing = bc_land & (cd < 0)
    if missing.any():
        have = np.nonzero(bc_land & (cd >= 0))[0]
        for i in np.nonzero(missing)[0]:
            j = have[np.argmin((grid.cx[have] - grid.cx[i]) ** 2 + (grid.cy[have] - grid.cy[i]) ** 2)]
            cd[i], csd[i] = cd[j], csd[j] if csd[i] < 0 else csd[i]
    owner[bc_land] = cd[bc_land]
    county = np.where(bc_land, csd, -1)

    # --- relief ---------------------------------------------------------------------------------------------------
    relief = np.zeros(n, dtype=np.int8)
    relief[is_land & (std_l >= HILLS_STD)] = 1
    relief[is_land & ((std_l >= MOUNTAINS_STD) | ((mean_l >= MOUNTAINS_MEAN) & (std_l >= HILLS_STD)))] = 2
    relief[is_land & ((mean_l >= PEAKS_MEAN) | ((relief == 2) & (max_l >= PEAKS_MAX)))] = 3

    # --- land cover -----------------------------------------------------------------------------------------------
    print("world: land cover")
    lx, ly, lc = raster_points(str(S.path("landcover")), world, LL_BBOX, 240)
    lc = lc.astype(np.int64)
    lcc = grid.cell_at(lx, ly)
    m = (lcc >= 0) & (lc >= 1) & (lc <= 19) & (lc != 18)
    hist = np.bincount(lcc[m] * 20 + lc[m], minlength=n * 20).reshape(n, 20).astype(np.float64)
    total = hist.sum(axis=1)
    share = lambda classes: hist[:, list(classes)].sum(axis=1) / np.maximum(total, 1)
    forest = share(FOREST_DECID + FOREST_EVERGREEN + FOREST_MIXED)
    group_ids = [2] + list(GROUPS)  # 2 stands for "forest" here; the type is picked below
    group_share = np.column_stack([forest] + [share(GROUPS[g]) for g in GROUPS])
    best = np.array(group_ids)[np.argmax(group_share, axis=1)]
    ftype = np.array([1, 2, 3])[np.argmax(np.column_stack([share(FOREST_DECID), share(FOREST_EVERGREEN), share(FOREST_MIXED)]), axis=1)]
    cover = np.where(best == 2, ftype, best)
    cover = np.where(share(URBAN) >= 0.30, 9, cover)
    cover = np.where(is_land & (total > 0), cover, 0).astype(np.int8)
    # Canada's land cover stops at the border: foreign land gets a plausible cover from its elevation
    blank = is_land & (total == 0)
    cover[blank] = np.where(mean_l[blank] >= 1900, 10, 2)
    pct = lambda v: np.where(bc_land & (total > 0), np.round(v * 100), 0).astype(int).tolist()
    pcts = {"forest": pct(forest), "crop": pct(share((15,))), "pasture": [0] * n, "grass": pct(share((10, 12))),
            "shrub": pct(share((8, 11))), "wetland": pct(share((14,))), "developed": pct(share(URBAN))}

    # --- rivers ---------------------------------------------------------------------------------------------------
    def elev_at(x, y):
        c = int(grid.cell_at(np.array([x]), np.array([y]))[0])
        return elev[c] if c >= 0 else 0.0

    rv = rivers(world, grid, elev_at)

    names = [str(v) for v in cds["CENSUS_DIVISION_NAME"]]
    abbrs = district_abbr(names)
    states = [{"fips": str(u), "abbr": a, "name": nm} for u, a, nm in zip(cds["CENSUS_DIVISION_ID"], abbrs, names)]
    counties = [{"geoid": str(u), "name": str(nm)} for u, nm in zip(csds["CENSUS_SUBDIVISION_ID"], csds["CENSUS_SUBDIVISION_NAME"])]
    out = {
        "version": 2,
        "grid": grid.to_dict(),
        "width": round(float(to_map(world.width)), 1), "height": round(float(to_map(world.height)), 1),
        "margin": round(float(to_map(70.0)), 1),
        "units_per_km": K,
        # map units = (BC Albers metres − offset) / 1000 · units_per_km, y down: lets the browser place live lon/lat data
        "projection": {"crs": "EPSG:3005", "x_offset_m": world.x_offset_m, "y_offset_m": world.y_offset_m},
        "owner": owner.tolist(), "county": county.astype(int).tolist(),
        "elev": np.round(elev).astype(int).tolist(), "elev_max": np.round(elev_max).astype(int).tolist(),
        "water": water.astype(int).tolist(), "relief": relief.astype(int).tolist(), "cover": cover.astype(int).tolist(),
        "pct": pcts, "tables": TABLES, "states": states, "counties": counties, "rivers": rv,
    }
    write_json("world", out)
    np.savez_compressed(WORK / "world.npz", owner=owner, county=county, water=water, cover=cover, relief=relief, elev=elev,
                        bc_land=bc_land, land_px=land_px, tot=tot,
                        **{"pct_" + k: np.array(v) for k, v in pcts.items()})
    print(f"world: land {int(is_land.sum()):,} (BC {int(bc_land.sum()):,}), lakes {int(is_lake.sum())}, "
          f"relief {np.bincount(relief[bc_land], minlength=4).tolist()}, cover {np.bincount(cover[bc_land], minlength=12).tolist()}, {len(rv)} rivers")
    return world, grid


if __name__ == "__main__":
    build()
