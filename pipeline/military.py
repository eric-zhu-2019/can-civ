"""military.json in usaciv's data contract, for British Columbia.

  installations  Department of National Defence land mapped in OpenStreetMap (landuse=military and military=* areas):
                 named parcels, with unnamed pieces folded into the nearest named one
  ranges         the largest training areas and ranges among them
  national       serving members and Veterans in BC (2021 Census, 98-10-0141 and 98-10-0142)
  areas          the same counts for each BC CMA and CA
  cities         municipalities that pass the Encampment rule

There is no open per-base headcount or provincial defence-spending table, so installations are sized by mapped area
and nothing is estimated.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile

import numpy as np
from shapely import contains_xy
from shapely.geometry import LineString, Polygon, shape
from shapely.ops import polygonize, unary_union

from common import OUT, RAW, WORK, World, to_3005, write_json
from hexgrid import HexGrid, to_map
import sources as S

FOLD_KM = 3.0          # unnamed pieces within this distance join the nearest named installation
MIN_UNNAMED_KM2 = 0.3  # unnamed pieces farther away are kept (named after their municipality) from this size
MAJOR_KM2 = 10.0
BASE_KM2 = 0.5
N_RANGES = 8
FLAGSHIPS = ["CFB Esquimalt - Dockyard", "CFB Comox"]  # the Pacific fleet's home port and 19 Wing: major on small land

COMPONENTS = [
    {"id": "navy", "name": "Royal Canadian Navy"},
    {"id": "air_force", "name": "Royal Canadian Air Force"},
    {"id": "army", "name": "Canadian Army"},
    {"id": "navy_reserve", "name": "Naval Reserve"},
    {"id": "army_reserve", "name": "Army Reserve"},
    {"id": "other", "name": "Other defence sites (cadets, shared)"},
]
# Name rules, first match wins (OpenStreetMap carries no service tag): documented in rules.components.
COMPONENT_RULES = [
    ("air_force", r"\bComox\b|\bWing\b|(Helicopter|Air|Patrol|Transport) Squadron|\bCFS\b|Radar|Air Force"),
    ("navy_reserve", r"\bHMCS\b|Naval Reserve"),
    ("navy", r"Esquimalt|Naden|Dockyard|Rocky Point|Colwood|Mary Hill|Work Point|Nanoose|CFMETR|Maritime|Naval|Bentinck|Albert Head|Heals"),
    ("other", r"Cadet|Cadets"),
    ("army_reserve", r"Armou?ry|Regiment|Brigade|Battalion|Field Artillery|Engineer|Rifles|Highlanders|Scottish|Dragoons|Hussars|Reserve|\bRTA\b|Service"),
    ("army", r"Vernon|Chilliwack|Chilcot|Jericho|Army|Camp\b|Range|Training Area"),
]
EXCLUDE = re.compile(r"Coast Guard|\bCCG\b|Lifeboat|RCMP|Police|Corrections|Fisheries|Legion|Fire Training|Danger Tree|air strip|Radiocommunication", re.I)
NAVAL = {"navy", "navy_reserve"}


def component_of(name: str) -> str:
    for comp, pat in COMPONENT_RULES:
        if re.search(pat, name or "", re.I):
            return comp
    return "other"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def geometry(e):
    """Overpass `out geom` element → shapely (multi)polygon in lon/lat, or None."""
    if e["type"] == "way":
        pts = [(p["lon"], p["lat"]) for p in e.get("geometry", [])]
        return Polygon(pts) if len(pts) >= 4 and pts[0] == pts[-1] else None
    outer, inner = [], []
    for m in e.get("members", []):
        g = m.get("geometry")
        if m.get("type") == "way" and g and len(g) >= 2:
            (inner if m.get("role") == "inner" else outer).append(LineString([(p["lon"], p["lat"]) for p in g]))
    if not outer:
        return None
    poly = unary_union(list(polygonize(unary_union(outer))))
    if inner:
        poly = poly.difference(unary_union(list(polygonize(unary_union(inner)))))
    return None if poly.is_empty else poly


def census_tables():
    """{DGUID: (name, population 17+, serving)} and {DGUID: veterans} for BC and its CMAs/CAs."""
    serving = {}
    with zipfile.ZipFile(S.path("caf_serving")) as z:
        with z.open("98100141.csv") as f:
            for row in csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                if len(row) < 9 or row[3] != "Total - Gender" or row[4] != "Total - Age":
                    continue
                g = row[2]
                if g == "2021A000259" or (g.startswith("2021S050") and row[1].endswith(", B.C.")):
                    serving[g] = (re.sub(r" \((CMA|CA)\), B\.C\.$", "", row[1]), int(row[6]), int(row[8]))
    cache = RAW / "defence" / "veterans_bc.csv"
    if not cache.exists():  # the source table is 4.5 GB unzipped: keep only BC totals
        keep = "Total - Religion,Total - Generation status,Total - Age,Total - Gender,Count,Total - Visible minority"
        with zipfile.ZipFile(S.path("caf_veterans")) as z, z.open("98100142.csv") as f, open(cache, "w") as out:
            for line in io.TextIOWrapper(f, encoding="utf-8-sig"):
                if keep in line and ("2021A000259" in line or re.search(r",2021S050[34]9\d\d,", line)):
                    out.write(line)
    veterans = {}
    with open(cache) as f:
        for row in csv.reader(f):
            veterans[row[2]] = int(row[14]) if row[14] else None
    return serving, veterans


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    bc_land, owner, county = w["bc_land"], w["owner"], w["county"]
    wj = json.loads((OUT / "world.json").read_text())
    abbr = [s["abbr"] for s in wj["states"]]
    geoids = [c["geoid"] for c in wj["counties"]]
    cities = json.loads((OUT / "cities.json").read_text())
    city_of = {}
    for c in cities:
        for cell in c["footprint"]:
            city_of.setdefault(cell, c["id"])
    csd_name = {c["geoid"]: c["name"] for c in wj["counties"]}
    csd_cma = {}
    for f in json.loads(S.path("census_subdivisions").read_text())["features"]:
        p = f["properties"]
        if p.get("CENSUS_METRO_AREA_ID"):
            csd_cma[str(p["CENSUS_SUBDIVISION_ID"])] = str(p["CENSUS_METRO_AREA_ID"])
    from shapely import STRtree
    csd_feats = [(str(f["properties"]["CENSUS_SUBDIVISION_ID"]), shape(f["geometry"]))
                 for f in json.loads(S.path("census_subdivisions").read_text())["features"]]
    csd_tree = STRtree([g for _, g in csd_feats])
    city_ids = {c["id"] for c in cities}

    def csd_at(e, n):
        from shapely.geometry import Point
        hit = csd_tree.query(Point(e, n), predicate="within")
        return csd_feats[int(hit[0])][0] if len(hit) else None

    land = np.nonzero(bc_land)[0]
    t = to_3005("EPSG:4326")

    def project(geom):
        import shapely
        return shapely.transform(geom, lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1])))

    def place(e, n):
        x, y = (float(v) for v in world.xy(e, n))
        c = int(grid.cell_at(np.array([x]), np.array([y]))[0])
        if c < 0 or not bc_land[c]:
            d = (grid.cx[land] - x) ** 2 + (grid.cy[land] - y) ** 2
            j = int(np.argmin(d))
            if d[j] > (2 * 1.74 * grid.r) ** 2:
                return None
            c = int(land[j])
        csd = csd_at(e, n)  # the subdivision the site lies in, not the one its 8 km hex is filed under
        return {"x": round(float(to_map(x)), 1), "y": round(float(to_map(y)), 1), "cell": c,
                "county": csd if csd in csd_name else geoids[county[c]] if county[c] >= 0 else None,
                # a municipality with no hex of its own (Esquimalt) counts for the city holding the site's hex
                "cbsa": csd if csd in city_ids else city_of.get(c), "state": abbr[owner[c]]}

    def cells_of(geom):
        e, n = world.en(grid.cx[land], grid.cy[land])
        inside = land[contains_xy(geom, e, n)]
        return sorted(int(c) for c in inside) or None

    # --- parcels ------------------------------------------------------------------------------------------------
    parcels = []
    for el in json.loads(S.path("osm_military").read_text())["elements"]:
        tags = el.get("tags", {})
        name = (tags.get("name") or "").strip()
        if tags.get("building") or EXCLUDE.search(name + " " + tags.get("operator", "")):
            continue
        g = geometry(el)
        if g is None or not g.is_valid and (g := g.buffer(0)).is_empty:
            continue
        g = project(g)
        parcels.append({"name": name, "kind": tags.get("military") or "", "geom": g, "area": g.area / 1e6,
                        "osm": f"{el['type']}/{el['id']}"})
    named = [p for p in parcels if p["name"] and not re.fullmatch(r"[A-Z]?\d+", p["name"])]
    # same name → one installation (a way and a relation for one base, a base split in pieces)
    by_name: dict[str, list] = {}
    for p in named:
        by_name.setdefault(p["name"], []).append(p)
    insts = []
    for name, ps in by_name.items():
        insts.append({"name": name, "geom": unary_union([p["geom"] for p in ps]), "parts": [], "kinds": {p["kind"] for p in ps}})
    # contained duplicates: a named piece inside a larger named installation of the same base folds into it
    insts.sort(key=lambda i: -i["geom"].area)
    kept = []
    for it in insts:
        host = next((k for k in kept if k["geom"].buffer(50).contains(it["geom"]) and component_of(k["name"]) == component_of(it["name"])), None)
        if host:
            host["parts"].append(it["name"])
        else:
            kept.append(it)
    insts = kept
    for p in parcels:
        if p in named:
            continue
        near = min(insts, key=lambda i: i["geom"].distance(p["geom"]), default=None)
        if near is not None and near["geom"].distance(p["geom"]) <= FOLD_KM * 1000:
            near["geom"] = unary_union([near["geom"], p["geom"]])
        elif p["area"] >= MIN_UNNAMED_KM2:
            insts.append({"name": "", "geom": p["geom"], "parts": [], "kinds": {p["kind"]}})

    out = []
    for it in insts:
        pt = it["geom"].representative_point()
        loc = place(pt.x, pt.y)
        if loc is None:
            continue
        name = it["name"] or f"Defence land, {csd_name.get(loc['county'], 'BC')}"
        comp = component_of(name)
        area = it["geom"].area / 1e6
        reserve = comp in ("navy_reserve", "army_reserve")
        curated = name in FLAGSHIPS
        tier = "major" if curated or (area >= MAJOR_KM2 and not reserve) else "base" if area >= BASE_KM2 else "site"
        big = area >= 50
        out.append({"id": f"{slug(name)}-{comp}", "name": name, "component": comp, "joint": False, "status": "act", "tier": tier,
                    "curated": curated, "area_km2": round(area, 2), **({"parts": sorted(it["parts"])} if it["parts"] else {}),
                    "cells": cells_of(it["geom"]) if big else None, **loc, "state_filed": loc["state"],
                    "_geom": it["geom"], "_kinds": it["kinds"]})
    order = {"major": 0, "base": 1, "site": 2}
    out.sort(key=lambda i: (order[i["tier"]], -i["area_km2"]))

    # --- ranges: the largest training areas and ranges ----------------------------------------------------------
    rng = [i for i in out if i["_kinds"] & {"range", "training_area", "danger_area"} or re.search(r"Range|Training Area|Camp\b", i["name"])]
    rng.sort(key=lambda i: -i["area_km2"])
    ranges = []
    for i in rng[:N_RANGES]:
        ranges.append({"id": i["id"], "name": i["name"], "component": i["component"], "area_km2": i["area_km2"],
                       "cells": i["cells"] or [i["cell"]], "state": i["state"], "hex_state": i["state"], "installation": i["name"]})

    # --- census: serving members and Veterans -------------------------------------------------------------------
    serving, veterans = census_tables()
    bc = serving["2021A000259"]
    areas = []
    for g, (name, pop17, n) in serving.items():
        if g == "2021A000259":
            continue
        code = g[-3:]
        members = sorted(c["id"] for c in cities if csd_cma.get(c["id"]) == code)
        areas.append({"id": code, "name": name, "kind": "CMA" if g[5:9] == "0503" else "CA", "population_17": pop17, "serving": n,
                      "serving_share": round(n / pop17, 4) if pop17 else None, "veterans": veterans.get(g),
                      "veteran_share": round(veterans[g] / pop17, 4) if veterans.get(g) and pop17 else None, "cities": members})
    areas.sort(key=lambda a: -(a["serving_share"] or 0))
    area_by = {a["id"]: a for a in areas}

    # --- Encampment ---------------------------------------------------------------------------------------------
    enc = {}
    for c in cities:
        a = area_by.get(csd_cma.get(c["id"], ""))
        if not a or not a["serving_share"]:
            continue
        ok_share = a["serving_share"] >= 0.01 or (a["serving"] >= 2000 and a["serving_share"] >= 0.003)
        here = [i for i in out if i["tier"] in ("major", "base") and i["component"] not in ("other",)
                and i["cbsa"] == c["id"]]
        if not (ok_share and here):
            continue
        wgt = lambda comps: sum(4 if i["tier"] == "major" else 1 for i in here if i["component"] in comps)
        enc[c["id"]] = {"tier": "fortress" if a["serving_share"] >= 0.03 else "garrison", "armed_forces": a["serving"],
                        "share": a["serving_share"], "naval": wgt(NAVAL) > wgt({"army", "army_reserve", "air_force"}),
                        "installations": [i["id"] for i in sorted(here, key=lambda i: -i["area_km2"])[:8]],
                        "installation_count": len(here), "area": a["id"]}

    for i in out:
        i.pop("_geom"), i.pop("_kinds")
    comps = [c for c in COMPONENTS if any(i["component"] == c["id"] for i in out)]
    write_json("military", {
        "version": 1,
        "vintage": {"installations": "OpenStreetMap, retrieved 2026-11", "personnel": "2021 Census", "acs": "2021 Census"},
        "sources": ["osm_military", "caf_census"],
        "rule": "A municipality gets an Encampment when a Navy, Air Force, Army or Reserve installation of tier major or base lies in it, "
                "and its CMA or CA has at least 1% of residents 17+ currently serving (or 2,000+ members and 0.3%): fortress from 3%, else garrison.",
        "rules": {
            "tier": f"Major: {MAJOR_KM2:g} km² or more of mapped land (Reserve sites never), or a flagship ({', '.join(FLAGSHIPS)}). "
                    f"Base: {BASE_KM2:g} km² or more. Site: smaller.",
            "installations": "Named Department of National Defence land in OpenStreetMap (landuse=military and military areas, not single buildings). "
                             f"Pieces sharing a name are one installation; unnamed pieces within {FOLD_KM:g} km join the nearest named one, "
                             f"larger unnamed ones ({MIN_UNNAMED_KM2:g} km²+) are kept under their municipality's name. Coast Guard and RCMP sites are left out.",
            "components": "OpenStreetMap does not tag the service, so it is read from the name: Comox, wings, squadrons and radar stations are the Air Force; "
                          "HMCS units the Naval Reserve; CFB Esquimalt's parcels and Nanoose the Navy; armouries and regiments the Army Reserve; cadet sites Other.",
            "ranges": f"The {N_RANGES} largest mapped training areas and ranges, drawn on the hexes their boundary covers (or the hex at their centre).",
            "encampment": "A municipality gets an Encampment when it hosts a major or base installation and its CMA/CA has at least 1% of residents 17+ "
                          "currently serving (or 2,000+ and 0.3%). Fortress from 3%, else garrison.",
            "names": "Names as mapped in OpenStreetMap.",
        },
        "flagships": FLAGSHIPS,
        "caveats": "Community-mapped boundaries, not an official inventory: small sites can be missing. Esquimalt has no city hex of its own, so "
                   "CFB Esquimalt's Dockyard, Naden and Work Point count for the city holding their hex. No per-base headcount is published; "
                   "census counts are where members live (17+, private households), not where they serve.",
        "components": comps,
        "installations": out,
        "ranges": ranges,
        "states": {},
        "national": {"serving": bc[2], "population_17": bc[1], "serving_share": round(bc[2] / bc[1], 4),
                     "veterans": veterans.get("2021A000259"), "veteran_share": round(veterans["2021A000259"] / bc[1], 4),
                     "scope": "British Columbia, residents 17+ in private households (2021 Census)"},
        "areas": areas,
        "cities": enc,
    })
    print(f"military: {len(out)} installations ({sum(i['tier'] == 'major' for i in out)} major, {sum(i['tier'] == 'base' for i in out)} base), "
          f"{len(ranges)} ranges, {len(areas)} CMAs/CAs, encampments {[(c, e['tier'], e['naval']) for c, e in enc.items()]}")


if __name__ == "__main__":
    build()
