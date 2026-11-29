"""trade.json in usaciv's data contract, for British Columbia: freight "trade routes" from the Canadian Freight Analysis
Framework (StatCan 23-10-0142, newest year 2017).

CFAF splits BC into two regions, the Vancouver CMA and the rest of BC; every other partner is off the map. So each
route joins a BC region with either the other BC region or a gateway: the border crossing its freight uses.

  Vancouver CMA      drawn from the City of Vancouver
  Rest of BC         drawn from Kamloops, where the Trans-Canada, Coquihalla and Yellowhead highways meet
  Kicking Horse Pass Calgary, the rest of Alberta and every province east (Trans-Canada Highway, CP main line)
  Yellowhead Pass    Edmonton (Yellowhead Highway, CN main line)
  Pacific Highway    the United States and Mexico, for Vancouver (Highway 99 / I-5, BNSF)
  Osoyoos            the United States and Mexico, for the rest of BC (Highway 97)

CFAF covers for-hire trucking, rail and air; marine and pipeline flows are not in it.
"""

from __future__ import annotations

import csv
import heapq
import io
import json
import zipfile
from collections import defaultdict

import numpy as np

from common import OUT, WORK, World, to_3005, write_json
from hexgrid import HexGrid, to_map
import sources as S

YEAR = "2017"
MODES = [("truck", "Truck (for-hire)", "Truck (for-hire)"), ("rail", "Rail", "Rail"), ("air", "Air", "Air")]
COMMODITIES = {  # CFAF commodity group → short id and name
    "Agricultural products [01, 02, 03, 04]": ("agri", "Agricultural products"),
    "Food [05, 06, 07, 08, 09]": ("food", "Food"),
    "Minerals [10, 11, 12, 13, 14]": ("minerals", "Minerals"),
    "Coal [15]": ("coal", "Coal"),
    "Fuel oils and crude petroleum [16, 17, 18, 19]": ("fuel", "Fuel oils and crude"),
    "Plastic and chemical products [20, 21, 22, 23, 24]": ("chem", "Plastics and chemicals"),
    "Forest products [25, 26, 27, 28, 29]": ("forest", "Forest products"),
    "Other manufactured goods [30, 34, 35, 38, 39, 40]": ("manuf", "Other manufactured goods"),
    "Base metals and articles of base metals [31, 32, 33]": ("metals", "Base metals"),
    "Automobiles and other transportation equipment [36, 37]": ("autos", "Vehicles and transport equipment"),
    "Waste and scrap [41]": ("waste", "Waste and scrap"),
    "Miscellaneous products [42]": ("misc", "Miscellaneous products (mixed freight)"),
}
BC = {"Vancouver, British Columbia": "VAN", "Rest of British Columbia": "RBC"}
GATEWAYS = {  # id → (name, short, lon, lat)
    "KHP": ("Kicking Horse Pass (Calgary, the rest of Alberta and the east)", "Kicking Horse Pass", -116.30, 51.45),
    "YHP": ("Yellowhead Pass (Edmonton)", "Yellowhead Pass", -118.45, 52.88),
    "USW": ("Pacific Highway crossing (United States and Mexico)", "Pacific Hwy crossing", -122.756, 49.004),
    "USI": ("Osoyoos crossing (United States and Mexico)", "Osoyoos crossing", -119.46, 49.005),
}
BC_ANCHOR = {"VAN": "Vancouver", "RBC": "Kamloops"}
ZONE_NAME = {"VAN": ("Vancouver CMA", "Vancouver"), "RBC": ("Rest of British Columbia", "Rest of BC")}
SKIP = {"Other international", "Yukon", "Northwest Territories", "Nunavut", "Territories"}  # no road gateway drawn


def gateway(bc_zone: str, partner: str) -> str | None:
    if partner in BC:
        return BC[partner]
    if partner == "United States and Mexico":
        return "USW" if bc_zone == "VAN" else "USI"
    if partner in SKIP or partner.startswith(("Yukon", "Northwest", "Nunavut")):
        return None
    if partner == "Edmonton, Alberta":
        return "YHP"
    return "KHP"


def read_flows():
    """{(origin, dest): {"value": {mode: $}, "tons": t, "tkm": tkm, "com": {commodity: $}}} for flows touching BC."""
    flows = defaultdict(lambda: {"value": defaultdict(float), "tons": 0.0, "tkm": 0.0, "com": defaultdict(float)})
    with zipfile.ZipFile(S.path("cfaf")) as z, z.open("23100142.csv") as f:
        r = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig"))
        h = next(r)
        I = {k: i for i, k in enumerate(h)}
        for x in r:
            if x[I["REF_DATE"]] != YEAR or not x[I["VALUE"]]:
                continue
            o = x[I["GEO"]].replace(", origin of shipments", "")
            d = x[I["Geography, destination of shipments"]].replace(", destination of shipments", "")
            if o not in BC and d not in BC:
                continue
            fl = flows[(o, d)]
            v = float(x[I["VALUE"]])
            c = x[I["Characteristics"]]
            if c == "Value":
                mode = next(m for m, label, _ in MODES if label == x[I["Mode of transportation"]])
                fl["value"][mode] += v
                fl["com"][x[I["Commodity group"]]] += v
            elif c == "Weight":
                fl["tons"] += v / 1000  # kg → tonnes
            elif c == "Tonne-kilometres":
                fl["tkm"] += v
    return flows


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    bc_land, owner = w["bc_land"], w["owner"]
    cities = json.loads((OUT / "cities.json").read_text())
    by_name = {c["name"]: c for c in cities}
    csd_cma = {}
    for f in json.loads(S.path("census_subdivisions").read_text())["features"]:
        p = f["properties"]
        csd_cma[str(p["CENSUS_SUBDIVISION_ID"])] = str(p.get("CENSUS_METRO_AREA_ID") or "")
    t = to_3005("EPSG:4326")
    land = np.nonzero(bc_land)[0]

    def land_cell(lon, lat):
        x, y = (float(v) for v in world.xy(*t.transform(lon, lat)))
        d = (grid.cx[land] - x) ** 2 + (grid.cy[land] - y) ** 2
        return int(land[int(np.argmin(d))])

    def anchor_of(cell, city=None):
        return {"cell": int(cell), "x": round(float(to_map(grid.cx[cell])), 1), "y": round(float(to_map(grid.cy[cell])), 1), "city": city}

    # --- route paths: cheapest chain of neighbouring hexes, highways first ------------------------------------------
    infra = json.loads((OUT / "infrastructure.json").read_text())
    road = {}
    for a, b, cls, _ in infra["roads"]:
        road[(a, b)] = road[(b, a)] = 1.0 if cls == 0 else 1.4
    rail = {(a, b) for a, b, _ in infra["rail"]} | {(b, a) for a, b, _ in infra["rail"]}

    def step(a, b):
        if (a, b) in road:
            return road[(a, b)]
        if (a, b) in rail:
            return 2.0
        return 4.0 if owner[b] >= 0 else 12.0

    def path(a, b):
        dist, prev, pq = {a: 0.0}, {}, [(0.0, a)]
        while pq:
            d, u = heapq.heappop(pq)
            if u == b:
                break
            if d > dist[u]:
                continue
            for v in grid.nb[u]:
                v = int(v)
                if v < 0:
                    continue
                nd = d + step(u, v)
                if nd < dist.get(v, 1e18):
                    dist[v], prev[v] = nd, u
                    heapq.heappush(pq, (nd, v))
        out = [b]
        while out[-1] != a:
            out.append(prev[out[-1]])
        return out[::-1]

    # --- zones ------------------------------------------------------------------------------------------------------
    zones = {}
    for zid, (name, short) in ZONE_NAME.items():
        members = [c for c in cities if (csd_cma.get(c["id"]) == "933") == (zid == "VAN")]
        members.sort(key=lambda c: -c["population"])
        a = by_name[BC_ANCHOR[zid]]
        zones[zid] = {"id": zid, "faf": [zid], "name": name, "short": short, "kind": "metro" if zid == "VAN" else "rest_of_state",
                      # the rest of BC spans every district: list none rather than all of them
                      "states": sorted({s for c in members for s in c["states"]}) if zid == "VAN" else [], "cities": [c["id"] for c in members],
                      "counties": len({cc for c in members for cc in c["counties"]}), "anchor": anchor_of(a["cell"], a["id"])}
    for gid, (name, short, lon, lat) in GATEWAYS.items():
        zones[gid] = {"id": gid, "faf": [gid], "name": name, "short": short, "kind": "gateway", "states": [], "cities": [], "counties": 0,
                      "anchor": anchor_of(land_cell(lon, lat))}

    # --- flows → routes ---------------------------------------------------------------------------------------------
    flows = read_flows()
    agg = defaultdict(lambda: {"value": defaultdict(float), "tons": 0.0, "tkm": 0.0, "com": defaultdict(float), "partners": defaultdict(float)})
    totals = {z: {"within": 0.0, "other_zones": 0.0, "import": 0.0, "export": 0.0} for z in BC.values()}
    partners = {z: defaultdict(lambda: defaultdict(float)) for z in BC.values()}
    for (o, d), fl in flows.items():
        val = sum(fl["value"].values()) / 1e6
        for side, other, outbound in ((o, d, True), (d, o, False)):
            z = BC.get(side)
            if not z:
                continue
            if other == side:
                if outbound:  # origin and destination are the same region: count it once
                    totals[z]["within"] += val
                continue
            foreign = other in ("United States and Mexico", "Other international")
            if foreign:
                totals[z]["export" if outbound else "import"] += val
            else:
                totals[z]["other_zones"] += val
            for m, v in fl["value"].items():
                partners[z][other][m] += v / 1e6
            g = gateway(z, other)
            if g is None or (g in BC.values() and not outbound):  # BC ⇄ BC counted once, from the origin side
                continue
            key = tuple(sorted((z, g)))
            A = agg[key]
            for m, v in fl["value"].items():
                A["value"][m] += v / 1e6
            for c, v in fl["com"].items():
                A["com"][c] += v / 1e6
            A["tons"] += fl["tons"] / 1e3
            A["tkm"] += fl["tkm"] / 1e6
            A["partners"][other if g not in BC.values() else "Both directions"] += val
    routes = []
    for (a, b), A in agg.items():
        tot = sum(A["value"].values())
        modes = {m: round(A["value"].get(m, 0) / tot, 4) for m, _, _ in MODES}
        p = path(zones[a]["anchor"]["cell"], zones[b]["anchor"]["cell"])
        ax, ay, bx, by = grid.cx[p[0]], grid.cy[p[0]], grid.cx[p[-1]], grid.cy[p[-1]]
        routes.append({"a": a, "b": b, "value_musd": round(tot, 1), "tons_k": round(A["tons"], 1), "tmiles_m": None, "tkm_m": round(A["tkm"], 1),
                       "modes": modes, "top_mode": max(modes, key=modes.get),
                       "top_commodity": COMMODITIES[max(A["com"], key=A["com"].get)][0],
                       "partners": [[n, round(v, 1)] for n, v in sorted(A["partners"].items(), key=lambda kv: -kv[1])[:6] if n != "Both directions"],
                       "dist_km": round(float(np.hypot(bx - ax, by - ay))), "path": [int(c) for c in p]})
    routes.sort(key=lambda r: -r["value_musd"])
    for k, r in enumerate(routes, 1):
        r["rank"] = k
    for z in BC.values():
        top = sorted(partners[z].items(), key=lambda kv: -sum(kv[1].values()))[:5]
        zones[z]["partners"] = [[n, round(sum(m.values()), 1), max(m, key=m.get)] for n, m in top]
        zones[z]["totals_musd"] = {k: round(v, 1) for k, v in totals[z].items()}
    for g in GATEWAYS:
        rs = [r for r in routes if g in (r["a"], r["b"])]
        zones[g]["partners"] = [[r["b"] if r["a"] == g else r["a"], r["value_musd"], r["top_mode"]] for r in rs]
        zones[g]["totals_musd"] = {"within": None, "other_zones": round(sum(r["value_musd"] for r in rs), 1), "import": None, "export": None}

    nat = {"domestic": round(sum(t["within"] for t in totals.values()) + sum(t["other_zones"] for t in totals.values())
                             - sum(r["value_musd"] for r in routes if {r["a"], r["b"]} == {"VAN", "RBC"}), 1),
           "import": round(sum(t["import"] for t in totals.values()), 1), "export": round(sum(t["export"] for t in totals.values()), 1)}
    write_json("trade", {
        "version": 1, "vintage": f"CFAF {YEAR}", "year": int(YEAR), "sources": ["cfaf"],
        "rule": "Freight to, from and within BC in the Canadian Freight Analysis Framework (2017, by value, both directions summed). CFAF splits BC "
                "into the Vancouver CMA and the rest of BC; freight with other provinces and the US is drawn to the border crossing it uses: "
                "Kicking Horse Pass for Calgary and everything east, Yellowhead Pass for Edmonton, the Pacific Highway (Vancouver) or Osoyoos "
                "(rest of BC) for the United States and Mexico. Air freight with other countries and with the territories is counted in the totals, not drawn.",
        "path_note": "CFAF records where freight starts and ends, not its route; the rest of BC is drawn from Kamloops, where its main highways meet, "
                     "and partners off the map from their gateway.",
        "units": {"value_musd": "million current Canadian dollars", "tons_k": "thousand tonnes", "tkm_m": "million tonne-kilometres"},
        "modes": [{"id": m, "name": n} for m, _, n in MODES],
        "commodities": {v[0]: v[1] for v in COMMODITIES.values()},
        "national_musd": nat,
        "zones": sorted(zones.values(), key=lambda z: z["id"]),
        "routes": routes,
    })
    print(f"trade: {len(routes)} routes {[(r['a'], r['b'], r['value_musd'], r['top_mode']) for r in routes]}; national {nat}")


if __name__ == "__main__":
    build()
