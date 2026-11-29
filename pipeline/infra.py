"""infrastructure.json in usaciv's data contract: roads and railways as links between neighbouring hexes, plus ports
and airports as sites.

  roads     BC Digital Road Atlas freeways and numbered highways
  rail      Natural Earth 1:10m railroads
  ports     Natural Earth 1:10m ports (no tonnage is published in one open table for BC ports, so `tons` is null)
  airports  OurAirports large and medium airports with scheduled service, with Statistics Canada passenger counts
"""

from __future__ import annotations

import io
import json
import re
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box, shape
from shapely.ops import linemerge

from common import CRS, OUT, WORK, World, to_3005, write_json
from hexgrid import HexGrid, to_map
import sources as S

MAIN_ROUTES = {"1", "3", "5", "16", "19", "97", "99"}  # the trunk network: Trans-Canada, Crowsnest, Coquihalla, Yellowhead, Island, 97, Sea-to-Sky
STEP_KM = 1.0
MIN_RUN = 3  # samples a line must spend in a hex to count (a line that only clips a corner is dropped)


def route_key(name: str):
    m = re.match(r"(\d+)", name or "")
    return (int(m.group(1)) if m else 10_000, name or "~")


def densify(xy: np.ndarray, step: float) -> np.ndarray:
    out = [xy[0]]
    for a, b in zip(xy[:-1], xy[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / step)))
        for k in range(1, n + 1):
            out.append(a + (b - a) * k / n)
    return np.array(out)


def links(grid: HexGrid, ok: np.ndarray, lines):
    """Rasterise polylines onto links between neighbouring hexes. `lines`: (xy km, class, name). Returns
    {(a, b): (class, name)} with a < b, keeping the best class and the lowest route number per link."""
    nbset = [set(int(j) for j in row if j >= 0) for row in grid.nb]
    out: dict[tuple[int, int], tuple[int, str | None]] = {}
    for xy, cls, name in lines:
        pts = densify(np.asarray(xy, float), STEP_KM)
        cells = grid.cell_at(pts[:, 0], pts[:, 1])
        # runs of consecutive samples in the same hex
        runs = []
        for c in cells:
            if runs and runs[-1][0] == c:
                runs[-1][1] += 1
            else:
                runs.append([int(c), 1])
        seq = [c for i, (c, n) in enumerate(runs) if c >= 0 and ok[c] and (n >= MIN_RUN or i in (0, len(runs) - 1))]
        for a, b in zip(seq[:-1], seq[1:]):
            if a == b:
                continue
            path = [a, b]
            if b not in nbset[a]:
                # walk the hexes on the straight line between the two centres
                t = np.linspace(0, 1, 40)
                wx = grid.cx[a] + (grid.cx[b] - grid.cx[a]) * t
                wy = grid.cy[a] + (grid.cy[b] - grid.cy[a]) * t
                walk = [int(c) for c in grid.cell_at(wx, wy)]
                path = [c for i, c in enumerate(walk) if (i == 0 or c != walk[i - 1]) and c >= 0 and ok[c]]
            for p, q in zip(path[:-1], path[1:]):
                if q not in nbset[p]:
                    continue
                key = (min(p, q), max(p, q))
                old = out.get(key)
                if old is None or (cls, route_key(name)) < (old[0], route_key(old[1])):
                    out[key] = (cls, name)
    return out


def road_lines(world: World):
    feats = json.loads(S.path("dra_roads").read_text())["features"]
    groups: dict[tuple, list] = {}
    for f in feats:
        p = f["properties"]
        if p.get("ROAD_CLASS") == "ferry" or p.get("FEATURE_TYPE") == "Ferry Route":
            continue
        num = (p.get("HIGHWAY_ROUTE_NUMBER") or "").strip()
        cls = 0 if p.get("ROAD_CLASS") == "freeway" or num in MAIN_ROUTES else 1
        groups.setdefault((cls, num), []).append(shape(f["geometry"]))
    out = []
    for (cls, num), geoms in groups.items():
        merged = linemerge(geoms)
        for ln in getattr(merged, "geoms", [merged]):
            if ln.length < 2000:
                continue
            x, y = world.xy(*np.asarray(ln.simplify(100).coords)[:, :2].T)
            out.append((np.column_stack([x, y]), cls, f"Hwy {num}" if num else None))
    return out


def rail_lines(world: World):
    e0, n1 = world.en(0, 0)
    e1, n0 = world.en(world.width, world.height)
    frame = box(float(e0), float(n0), float(e1), float(n1))
    out = []
    for key in ("ne_rail", "ne_rail_na"):
        g = gpd.read_file(S.path(key), bbox=(-142, 45.5, -111, 62)).to_crs(CRS).clip(frame)
        for rank, geom in zip(g["scalerank"], g.geometry):
            if geom is None or geom.is_empty:
                continue
            for ln in getattr(geom, "geoms", [geom]):
                if ln.geom_type == "LineString" and ln.length >= 2000:
                    x, y = world.xy(*np.asarray(ln.simplify(200).coords)[:, :2].T)
                    out.append((np.column_stack([x, y]), 0 if rank <= 6 else 1, None))
    return out


def site_cell(grid: HexGrid, bc_land: np.ndarray, x: float, y: float):
    """The BC land hex at a point, else the nearest within two hexes."""
    c = int(grid.cell_at(np.array([x]), np.array([y]))[0])
    if c >= 0 and bc_land[c]:
        return c
    land = np.nonzero(bc_land)[0]
    d = (grid.cx[land] - x) ** 2 + (grid.cy[land] - y) ** 2
    j = int(np.argmin(d))
    return int(land[j]) if d[j] <= (2 * 1.74 * grid.r) ** 2 else None


def norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower().replace("saint", "st"))


def passengers():
    with zipfile.ZipFile(S.RAW / S.FILES["air_passengers"]["file"]) as z:
        name = next(n for n in z.namelist() if "MetaData" not in n)
        d = pd.read_csv(io.BytesIO(z.read(name)), encoding="utf-8-sig")
    d = d[d["GEO"].str.endswith(", British Columbia") & (d["Air passenger traffic"] == "Passengers enplaned") & d["VALUE"].notna()]
    out = {}
    for geo, grp in d.groupby("GEO"):
        grp = grp.sort_values("REF_DATE")
        last = grp.iloc[-1]
        prev = grp[grp["REF_DATE"] == last["REF_DATE"] - 1]  # only the year just before, so the change is year on year
        out[norm(geo.split(",")[0])] = (int(last["VALUE"]), int(last["REF_DATE"]), int(prev["VALUE"].iloc[0]) if len(prev) else None)
    return out


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    owner, bc_land, county = w["owner"], w["bc_land"], w["county"]
    wj = json.loads((OUT / "world.json").read_text())
    abbr = [s["abbr"] for s in wj["states"]]
    counties = [c["geoid"] for c in wj["counties"]]
    cities = json.loads((OUT / "cities.json").read_text())
    city_of = {}
    for c in cities:
        for cell in c["footprint"]:
            city_of.setdefault(cell, c["id"])
    ok = owner >= 0  # links join BC land hexes only

    roads = links(grid, ok, road_lines(world))
    rail = links(grid, ok, rail_lines(world))
    print(f"infra: {len(roads)} road links ({sum(1 for v in roads.values() if v[0] == 0)} main), {len(rail)} rail links")

    t = to_3005("EPSG:4326")

    def place(lon, lat):
        x, y = (float(v) for v in world.xy(*t.transform(lon, lat)))
        cell = site_cell(grid, bc_land, x, y)
        if cell is None:
            return None
        return {"x": round(float(to_map(x)), 1), "y": round(float(to_map(y)), 1), "cell": cell,
                "county": counties[county[cell]] if county[cell] >= 0 else None, "cbsa": city_of.get(cell), "state": abbr[owner[cell]]}

    ports = []
    pg = gpd.read_file(S.path("ne_ports"), bbox=(-140, 48, -113, 61))
    for name, rank, geom in sorted(zip(pg["name"], pg["scalerank"], pg.geometry), key=lambda r: (r[1], r[0])):
        loc = place(geom.x, geom.y)
        if loc:
            ports.append({"id": norm(name), "name": name, "type": "coastal", "rank": len(ports) + 1, "tons": None, "domestic": None,
                          "foreign": None, "imports": None, "exports": None, "year": None, **loc})

    pax = passengers()
    a = pd.read_csv(S.path("airports"))
    a = a[(a["iso_region"] == "CA-BC") & a["type"].isin(["large_airport", "medium_airport"]) & (a["scheduled_service"] == "yes")]
    airports = []
    for _, r in a.iterrows():
        loc = place(r["longitude_deg"], r["latitude_deg"])
        if not loc:
            continue
        city = str(r["municipality"])
        # StatCan lists places, sometimes several per city (an airport and a seaplane harbour): take the busiest
        key = norm(city)
        hits = [v for k, v in pax.items() if k == key or k.startswith(key) or key.startswith(k)]
        hit = max(hits, key=lambda v: v[0]) if hits else None
        n, year, prev = hit if hit else (None, None, None)
        hub = None if n is None else "L" if n >= 3_000_000 else "M" if n >= 500_000 else "S" if n >= 50_000 else "N"
        airports.append({"id": r["iata_code"] if isinstance(r["iata_code"], str) else r["ident"], "name": r["name"], "city": city, "hub": hub,
                         "enplanements": n, "enplanements_prev": prev, "cargo_lbs": None, "year": year, **loc})
    airports.sort(key=lambda x: -(x["enplanements"] or 0))
    print(f"infra: {len(ports)} ports, {len(airports)} airports ({sum(1 for x in airports if x['enplanements'])} with passenger counts); "
          f"busiest {[(x['id'], x['enplanements']) for x in airports[:4]]}")

    write_json("infrastructure", {
        "version": 1,
        "vintage": {"roads": "BC Digital Road Atlas", "rail": "Natural Earth 1:10m railroads", "ports": "Natural Earth 1:10m ports",
                    "airports": "OurAirports; Statistics Canada 23-10-0253 passengers enplaned"},
        "sources": ["dra", "natural_earth", "airports"],
        "rules": {
            "roads": "Freeways and numbered highways from the BC Digital Road Atlas, drawn as links between neighbouring hexes. Main routes are freeways and Highways 1, 3, 5, 16, 19, 97 and 99; other numbered highways are the second class. Ferries are not drawn.",
            "rail": "Natural Earth 1:10m railroads: map art, not a full network (older alignments, not every line).",
            "ports": "Natural Earth 1:10m ports in BC, ordered by Natural Earth's scale rank. No tonnage: BC has no single open table of port tonnage.",
            "airports": "Large and medium airports with scheduled service (OurAirports), with passengers enplaned in the latest year Statistics Canada reports for that place (table 23-10-0253); null where it reports none."},
        "road_classes": [{"id": "interstate", "name": "Main highway"}, {"id": "major", "name": "Highway"}],
        "rail_tiers": [{"id": "main", "name": "Main line"}, {"id": "secondary", "name": "Secondary line"}],
        "hubs": {"L": "Large hub", "M": "Medium hub", "S": "Small hub", "N": "Local airport"},
        "roads": [[a, b, cls, name] for (a, b), (cls, name) in sorted(roads.items())],
        "rail": [[a, b, tier] for (a, b), (tier, _) in sorted(rail.items())],
        "ports": ports, "airports": airports})


if __name__ == "__main__":
    build()
