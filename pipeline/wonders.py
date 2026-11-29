"""wonders.json in usaciv's data contract, for British Columbia. Each wonder is chosen by a published rule:

  national_park        BC's national parks and park reserves, ranked by Parks Canada attendance 2024–25
  park_unit            the 8 largest provincial parks, ranked by area (BC Parks publishes no open attendance table)
  research_university  the four research universities named in BC's University Act, alphabetically
  landmark             a few hand-picked landmarks, alphabetically
"""

from __future__ import annotations

import csv
import json
import re

import numpy as np
from shapely import unary_union
from shapely.geometry import shape

from common import OUT, WORK, World, to_3005, write_json
from hexgrid import HexGrid, to_map
import sources as S

N_PROVINCIAL = 8

# national parks: CLAB names → (id, short name, Parks Canada attendance place name)
NATIONAL = {
    "Pacific Rim National Park Reserve of Canada": ("pc-PRIM", "Pacific Rim", "Pacific Rim National Park Reserve", "coastal"),
    "Mount Revelstoke National Park of Canada": ("pc-GLRE", "Mount Revelstoke & Glacier", "Mount Revelstoke & Glacier National Parks", "natural"),
    "Glacier National Park of Canada": ("pc-GLRE", "Mount Revelstoke & Glacier", "Mount Revelstoke & Glacier National Parks", "natural"),
    "Yoho National Park of Canada": ("pc-YOHO", "Yoho", "Yoho National Park", "natural"),
    "Kootenay National Park of Canada": ("pc-KOOT", "Kootenay", "Kootenay National Park", "natural"),
    "Southern Gulf Islands National Park Reserve of Canada": ("pc-GULF", "Gulf Islands", "Gulf Islands National Park Reserve", "coastal"),
    "Gwaii Haanas National Park Reserve and Haida Heritage Site": ("pc-GWAI", "Gwaii Haanas",
        "Gwaii Haanas National Park Reserve, National Marine Conservation Area Reserve, and Haida Heritage Site", "coastal"),
}
FULL_NAME = {"pc-PRIM": "Pacific Rim National Park Reserve", "pc-GLRE": "Mount Revelstoke & Glacier National Parks", "pc-YOHO": "Yoho National Park",
             "pc-KOOT": "Kootenay National Park", "pc-GULF": "Gulf Islands National Park Reserve",
             "pc-GWAI": "Gwaii Haanas National Park Reserve and Haida Heritage Site"}

# Main-campus positions (lon, lat).
UNIVERSITIES = [
    ("uni-SFU", "Simon Fraser University", "SFU", -122.9199, 49.2781),
    ("uni-UBC", "University of British Columbia", "UBC", -123.2460, 49.2606),
    ("uni-UNBC", "University of Northern British Columbia", "UNBC", -122.8131, 53.8925),
    ("uni-UVIC", "University of Victoria", "UVic", -123.3117, 48.4634),
]
LANDMARKS = [
    ("lm-BUTC", "Butchart Gardens", "Butchart Gardens", -123.4699, 48.5636, "National Historic Site of Canada (2004): the gardens in a worked-out limestone quarry."),
    ("lm-PARL", "British Columbia Parliament Buildings", "Parliament Buildings", -123.3707, 48.4196, "The legislature of British Columbia, opened 1898."),
    ("lm-SGAN", "SGang Gwaay Llnagaay", "SGang Gwaay", -131.2203, 52.0948, "Haida village site with standing mortuary and memorial poles; UNESCO World Heritage Site (1981)."),
    ("lm-STAN", "Stanley Park", "Stanley Park", -123.1443, 49.3043, "Vancouver's 405-hectare urban park, National Historic Site of Canada (1988)."),
]


def attendance():
    out = {}
    with open(S.path("parks_attendance"), encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if len(row) >= 2 and re.sub(r"[,\s]", "", row[1]).isdigit():
                out[row[0].strip()] = int(re.sub(r"[,\s]", "", row[1]))
    return out


def title(s: str) -> str:
    s = s.replace("?", "ʔ").title().replace("'S ", "'s ")
    return re.sub(r"\b(And|Of|The)\b", lambda m: m.group(0).lower(), s)


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    bc_land, owner, county = w["bc_land"], w["owner"], w["county"]
    wj = json.loads((OUT / "world.json").read_text())
    abbr = [s["abbr"] for s in wj["states"]]
    counties = [c["geoid"] for c in wj["counties"]]
    city_of = {}
    for c in json.loads((OUT / "cities.json").read_text()):
        for cell in c["footprint"]:
            city_of.setdefault(cell, c["id"])
    land = np.nonzero(bc_land)[0]

    def place(x, y):
        c = int(grid.cell_at(np.array([x]), np.array([y]))[0])
        if c < 0 or not bc_land[c]:
            c = int(land[np.argmin((grid.cx[land] - x) ** 2 + (grid.cy[land] - y) ** 2)])
        return {"x": round(float(to_map(x)), 1), "y": round(float(to_map(y)), 1), "cell": c,
                "county": counties[county[c]] if county[c] >= 0 else None, "cbsa": city_of.get(c), "state": abbr[owner[c]]}

    def cells_of(geom):
        """BC land hexes whose centre lies in the park (protected land), or None for a park smaller than a hex."""
        from shapely import contains_xy
        e, n = world.en(grid.cx[land], grid.cy[land])
        inside = land[contains_xy(geom, e, n)]
        return sorted(int(c) for c in inside) if len(inside) > 1 else None

    def anchor(geom):
        pt = geom.representative_point()
        return world.xy(pt.x, pt.y)

    visits = attendance()
    wonders = []

    # --- national parks -------------------------------------------------------------------------------------------
    groups: dict[str, list] = {}
    for f in json.loads(S.path("national_parks").read_text())["features"]:
        name = f["properties"]["ENGLISH_NAME"]
        if name in NATIONAL:
            groups.setdefault(NATIONAL[name][0], []).append(shape(f["geometry"]))
    parks = []
    for pid, geoms in groups.items():
        info = next(v for v in NATIONAL.values() if v[0] == pid)
        geom = unary_union(geoms)
        x, y = anchor(geom)
        parks.append({"id": pid, "name": FULL_NAME[pid], "short": info[1], "kind": info[3], "rule": "national_park",
                      "metrics": {"visits": visits.get(info[2]), "year": 2025, "area_km2": round(geom.area / 1e6), "unit_type": "National Park"},
                      **place(x, y), "cells": cells_of(geom), "curated": False})
    parks.sort(key=lambda p: -(p["metrics"]["visits"] or 0))
    for k, p in enumerate(parks, 1):
        p["rank"] = k
    wonders += parks

    # --- the largest provincial parks -------------------------------------------------------------------------------
    prov = [f for f in json.loads(S.path("provincial_parks").read_text())["features"] if f["properties"]["PROTECTED_LANDS_DESIGNATION"] == "PROVINCIAL PARK"]
    prov.sort(key=lambda f: -(f["properties"]["OFFICIAL_AREA_HA"] or 0))
    for k, f in enumerate(prov[:N_PROVINCIAL], 1):
        p = f["properties"]
        geom = shape(f["geometry"])
        name = re.sub(r"\s*\[A\.K\.A\..*\]", "", title(p["PROTECTED_LANDS_NAME"]))
        x, y = anchor(geom)
        est = str(p.get("ESTABLISHMENT_DATE") or "")[:4]
        wonders.append({"id": f"bcp-{k}", "name": name, "short": name.replace(" Park", "").replace(" Wilderness", ""), "kind": "natural", "rule": "park_unit", "rank": k,
                        "metrics": {"visits": None, "year": None, "area_km2": round((p["OFFICIAL_AREA_HA"] or 0) / 100), "unit_type": "Provincial Park",
                                    "established": int(est) if est.isdigit() else None},
                        **place(x, y), "cells": cells_of(geom), "curated": False})

    # --- universities and landmarks ---------------------------------------------------------------------------------
    t = to_3005("EPSG:4326")
    for k, (uid, name, short, lon, lat) in enumerate(UNIVERSITIES, 1):
        x, y = world.xy(*t.transform(lon, lat))
        wonders.append({"id": uid, "name": name, "short": short, "kind": "university", "rule": "research_university", "rank": k,
                        "metrics": {"rd_usd": None, "federal_usd": None, "year": None, "enrollment": None, "enrollment_year": None, "r1": True, "med_school": uid == "uni-UBC"},
                        **place(float(x), float(y)), "cells": None, "curated": False})
    for k, (lid, name, short, lon, lat, note) in enumerate(LANDMARKS, 1):
        x, y = world.xy(*t.transform(lon, lat))
        wonders.append({"id": lid, "name": name, "short": short, "kind": "landmark", "rule": "landmark", "rank": k,
                        "metrics": {"designated": None, "note": note}, **place(float(x), float(y)), "cells": None, "curated": True, "listed_as": name})

    total_visits = sum(p["metrics"]["visits"] or 0 for p in parks)
    write_json("wonders", {
        "version": 1,
        "vintage": {"parks": "Parks Canada attendance 2024–25", "boundaries": "CLAB national parks; BC Parks", "universities": "BC University Act", "landmarks": "chosen by this project"},
        "sources": ["parks"],
        "rules": [
            {"id": "national_park", "kind": "natural", "kinds": ["natural", "coastal"], "year": 2025,
             "text": "BC's national parks and national park reserves, ranked by Parks Canada's attendance for 2024–25. Parks Canada reports Mount Revelstoke and Glacier together, so they are one wonder."},
            {"id": "park_unit", "kind": "natural", "kinds": ["natural"], "year": None,
             "text": f"The {N_PROVINCIAL} largest provincial parks by official area. BC Parks publishes no open attendance table, so these are ranked by size, not visits."},
            {"id": "research_university", "kind": "university", "year": None,
             "text": "The four research universities named in BC's University Act, alphabetically, at their main campuses."},
            {"id": "landmark", "kind": "landmark", "curated": True,
             "text": "Hand-picked by this project and listed alphabetically: an editorial choice, not a ranking."},
        ],
        "national": {"park_visits": total_visits, "park_visits_year": 2025, "r1_universities": len(UNIVERSITIES)},
        "wonders": wonders,
    })
    print(f"wonders: {len(wonders)} ({len(parks)} national parks, {N_PROVINCIAL} provincial parks, {len(UNIVERSITIES)} universities, {len(LANDMARKS)} landmarks); "
          f"visits {[(p['short'], p['metrics']['visits']) for p in parks]}")


if __name__ == "__main__":
    build()
