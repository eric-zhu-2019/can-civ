"""lenses.json, resources.json and sources.json in usaciv's data contract, for British Columbia.
Also fills each regional district's `energy` in states.json from the mapped resources."""

from __future__ import annotations

import json

import numpy as np

from common import OUT, WORK, World, to_3005, write_json
from hexgrid import HexGrid, to_map
import people
import sources as S

GROUPS = [{"id": "people", "name": "People"}, {"id": "prosperity", "name": "Prosperity"}, {"id": "knowledge", "name": "Knowledge"},
          {"id": "life", "name": "Daily life"}, {"id": "land", "name": "Land"}]

# id, group, name, icon, emoji, unit, format, scale, higher_is, ramp, source, description  (ids and ramps follow usaciv)
LENSES = [
    ("density", "people", "Population", "l-people", "👥", "people / km²", "int", "log", "neutral",
     ["#1b1035", "#4b2377", "#9a3b8a", "#e0645e", "#f9b24a", "#fff3a8"], "census_profile",
     "Residents per km² of the hex: 2021 Census dissemination-area populations placed at their dissemination blocks and summed per hex."),
    ("income", "prosperity", "Income", "l-income", "💵", "median household income, $", "usd", "linear", "good",
     ["#3a1c0b", "#7a4413", "#b8781f", "#e3b23c", "#f6e27f", "#fffbe0"], "census_profile",
     "Median total income of households in 2020 (2021 Census), for the municipality, electoral area or reserve that covers most of the hex."),
    ("home", "prosperity", "Home value", "l-home", "🏠", "average home value, $", "usd", "log", "neutral",
     ["#0b2a2e", "#165a5c", "#2f8f83", "#7cc29a", "#d4ecb0", "#ffffe0"], "census_profile",
     "Average value of owner-occupied dwellings (2021 Census), for the census subdivision that covers most of the hex."),
    ("age", "people", "Median age", "l-age", "🎂", "years", "years", "linear", "neutral",
     ["#00224e", "#35456c", "#666970", "#948e77", "#c8b866", "#fee838"], "census_profile",
     "Median age of residents (2021 Census), for the census subdivision that covers most of the hex."),
    ("foreign_born", "people", "Immigrants", "l-foreign-born", "🌍", "share of residents who are immigrants", "pct", "linear", "neutral",
     ["#0b0405", "#382a54", "#395d9c", "#3497a9", "#60ceac", "#def5e5"], "census_profile",
     "Share of residents in private households who are immigrants (landed in Canada), 2021 Census."),
    ("bachelors", "knowledge", "Degrees", "l-degrees", "🎓", "adults 25–64 with a bachelor's degree or higher", "pct", "linear", "good",
     ["#08203e", "#0f4c81", "#2a7fc1", "#5fa8e0", "#a6d1f2", "#eaf5ff"], "census_profile",
     "Share of people aged 25 to 64 with a bachelor's degree or higher (2021 Census)."),
    ("homeownership", "life", "Homeowners", "l-homeownership", "🔑", "occupied homes lived in by their owner", "pct", "linear", "neutral",
     ["#1c1a05", "#45410f", "#76701d", "#a8a033", "#d4ce62", "#f8f6c4"], "census_profile",
     "Share of private households that own their home (2021 Census)."),
    ("forest", "land", "Forest", "l-forest", "🌲", "share of land", "pct", "linear", "neutral",
     ["#0b1f0f", "#14401c", "#1f6b2b", "#3a9443", "#7fc07a", "#d5efcd"], "landcover",
     "Share of the hex's land under needleleaf, broadleaf or mixed forest (2020 Land Cover of Canada)."),
    ("farmland", "land", "Farmland", "l-farmland", "🚜", "share of land", "pct", "linear", "neutral",
     ["#141d05", "#2f4510", "#557019", "#84a02a", "#b8cf55", "#eef7b8"], "landcover",
     "Share of the hex's land under cropland (2020 Land Cover of Canada; it does not separate pasture)."),
    ("developed", "land", "Built-up", "l-developed", "🏙️", "share of land", "pct", "linear", "neutral",
     ["#121218", "#2c2c3c", "#4b4b66", "#727294", "#a3a3c2", "#e2e2f0"], "landcover",
     "Share of the hex's land that is urban and built-up (2020 Land Cover of Canada)."),
]

RESOURCE_TYPES = [
    {"id": "hydro", "name": "Hydroelectric dam", "category": "energy", "emoji": "💧", "icon": "r-hydro", "color": "#3fa7d6", "unit": "MW", "source": "nacei",
     "description": "Hydro plants of at least 25 MW (NRCan / NACEI, 2017). Value is the plant's capacity."},
    {"id": "gas_plant", "name": "Gas power plant", "category": "energy", "emoji": "⚡", "icon": "r-gas_plant", "color": "#f08a24", "unit": "MW", "source": "nacei",
     "description": "Natural-gas power plants of at least 100 MW (NRCan / NACEI, 2017)."},
    {"id": "wind", "name": "Wind farms", "category": "energy", "emoji": "🌬️", "icon": "r-wind", "color": "#9fd8cb", "unit": "MW", "source": "nacei",
     "description": "Wind farms of 1 MW or more (NRCan / NACEI, 2017)."},
    {"id": "solar", "name": "Solar farms", "category": "energy", "emoji": "☀️", "icon": "r-solar", "color": "#ffc93c", "unit": "MW", "source": "nacei",
     "description": "Solar farms of 1 MW or more (NRCan / NACEI, 2017)."},
    {"id": "gas", "name": "Natural gas field", "category": "energy", "emoji": "🔥", "icon": "r-gas", "color": "#8fb3c9", "unit": "wells", "source": "bcer_wells",
     "description": "Hexes with at least 40 active producing gas wells (BC Energy Regulator). Value is the number of wells in the hex."},
    {"id": "coal_mine", "name": "Coal mine", "category": "mineral", "emoji": "⛏️", "icon": "r-coal_mine", "color": "#4a4038", "unit": "", "source": "minfile",
     "description": "Producing coal mines (BC MINFILE)."},
    {"id": "copper", "name": "Copper mine", "category": "mineral", "emoji": "🥉", "icon": "r-copper", "color": "#b87333", "unit": "", "source": "minfile",
     "description": "Producing mines whose first listed metal is copper (BC MINFILE)."},
    {"id": "gold", "name": "Gold mine", "category": "mineral", "emoji": "🥇", "icon": "r-gold", "color": "#d4af37", "unit": "", "source": "minfile",
     "description": "Producing mines whose first listed metal is gold (BC MINFILE)."},
    {"id": "silver", "name": "Silver mine", "category": "mineral", "emoji": "🥈", "icon": "r-silver", "color": "#b8c0c8", "unit": "", "source": "minfile",
     "description": "Producing mines whose first listed metal is silver (BC MINFILE)."},
    {"id": "molybdenum", "name": "Molybdenum mine", "category": "mineral", "emoji": "🔩", "icon": "r-molybdenum", "color": "#6f7f8f", "unit": "", "source": "minfile",
     "description": "Producing mines whose first listed metal is molybdenum (BC MINFILE)."},
    {"id": "lead_zinc", "name": "Lead-zinc mine", "category": "mineral", "emoji": "🪨", "icon": "r-lead_zinc", "color": "#7d8a99", "unit": "", "source": "minfile",
     "description": "Producing mines whose first listed metal is zinc or lead (BC MINFILE)."},
    {"id": "sawmill", "name": "Sawmill", "category": "agri", "emoji": "🪚", "icon": "r-sawmill", "color": "#c9a45c", "unit": "M board ft/yr", "source": "mills",
     "description": "Operating lumber mills with an estimated capacity of at least 100 million board feet a year (BC Ministry of Forests)."},
    {"id": "pulp", "name": "Pulp & paper mill", "category": "agri", "emoji": "📜", "icon": "r-pulp", "color": "#e6dcc0", "unit": "k tonnes/yr", "source": "mills",
     "description": "Operating pulp and paper mills (BC Ministry of Forests)."},
]
METALS = {"CU": "copper", "AU": "gold", "AG": "silver", "CL": "coal_mine", "MO": "molybdenum", "ZN": "lead_zinc", "PB": "lead_zinc"}


def feats(key):
    return json.loads(S.path(key).read_text())["features"]


def lenses(grid: HexGrid, w, wj, p_csd):
    n = grid.size
    bc = w["bc_land"]
    county = w["county"]
    csd_order = [c["geoid"] for c in wj["counties"]]
    cell_pop = np.load(WORK / "cell_pop.npy")
    rows = {u: people.econ(p_csd.loc[u], None) for u in csd_order if u in p_csd.index}
    field = {"income": "median_income", "home": "home_value", "age": "median_age", "foreign_born": "foreign_born",
             "bachelors": "bachelors", "homeownership": "homeownership"}
    out = []
    for lid, group, name, icon, emoji, unit, fmt, scale, higher, ramp, source, desc in LENSES:
        vals: list = [None] * n
        if lid == "density":
            for i in np.nonzero(bc)[0]:
                vals[i] = round(float(cell_pop[i] / grid.area_km2), 2)
        elif lid in field:
            per = [rows.get(u, {}).get(field[lid]) for u in csd_order]
            for i in np.nonzero(bc & (county >= 0))[0]:
                vals[i] = per[county[i]]
        else:
            key = {"forest": "pct_forest", "farmland": "pct_crop", "developed": "pct_developed"}[lid]
            for i in np.nonzero(bc & (w["cover"] > 0))[0]:
                vals[i] = round(float(w[key][i]) / 100, 3)
        have = np.array([v for v in vals if v is not None], dtype=float)
        lo, hi = (np.percentile(have, [2, 98]) if len(have) else (0.0, 1.0))
        if scale == "log":
            lo = max(lo, float(have[have > 0].min()) if (have > 0).any() else 0.1, 0.1)
        if hi <= lo:
            hi = lo + 1e-6
        sig = lambda v: float(f"{v:.2g}") if fmt in ("pct", "int") else float(f"{v:.3g}")
        out.append({"id": lid, "group": group, "name": name, "icon": icon, "emoji": emoji, "unit": unit, "format": fmt, "scale": scale,
                    "domain": [sig(lo), sig(hi)], "ramp": ramp, "higher_is": higher, "source": source,
                    "description": desc + " Colours span the 2nd–98th percentile of hexes; values beyond are drawn at the end colours.",
                    "values": vals})
    write_json("lenses", {"vintage": "2021 Census", "groups": GROUPS, "lenses": out})


def resources(world: World, grid: HexGrid, w, wj, cities):
    t = to_3005("EPSG:4326")
    bc, owner = w["bc_land"], w["owner"]
    abbr = [s["abbr"] for s in wj["states"]]
    city_of = {}
    for c in cities:
        for cell in c["footprint"]:
            city_of.setdefault(cell, c["id"])
    items = []

    def add(kind, name, lon, lat, value, detail, km=None):
        x, y = km if km else world.xy(*t.transform(lon, lat))
        cell = int(grid.cell_at(np.array([float(x)]), np.array([float(y)]))[0])
        if cell < 0 or not bc[cell]:
            return
        items.append({"type": kind, "name": name, "x": round(float(to_map(x)), 1), "y": round(float(to_map(y)), 1), "cell": cell,
                      "value": value, "detail": detail, "state": abbr[owner[cell]], "cbsa": city_of.get(cell)})

    seen = set()
    for key in ("plants_all", "plants_renew"):
        for f in feats(key):
            p = f["properties"]
            name = (p.get("Facility") or "").strip()
            k = (name.lower(), round(p["Latitude"], 2))
            if k in seen:
                continue
            seen.add(k)
            src = (p.get("PrimSource") or "").lower()
            kind = "hydro" if "hydro" in src else "wind" if "wind" in src else "solar" if "solar" in src else "gas_plant" if "gas" in src else None
            mw = p.get("Total_MW") or 0
            if kind is None or (kind == "hydro" and mw < 25):
                continue
            add(kind, name, p["Longitude"], p["Latitude"], round(mw), (p.get("Owner") or p.get("Operator") or "").strip())
    for f in feats("mines"):
        p = f["properties"]
        codes = [p.get(f"COMMODITY_CODE{k}") for k in range(1, 9) if p.get(f"COMMODITY_CODE{k}")]
        kind = next((METALS[c] for c in codes if c in METALS), None)
        if kind:
            descr = ", ".join(d for d in (p.get(f"COMMODITY_DESCRIPTION{k}") for k in range(1, 5)) if d)
            add(kind, (p.get("MINFILE_NAME1") or "").title(), p["LONGITUDE_DECIMAL"], p["LATITUDE_DECIMAL"], None, descr)
    for f in feats("mills"):
        p = f["properties"]
        if str(p.get("STATUS", "")).lower() not in ("op", "operating"):
            continue
        prod = str(p.get("PRODUCT_CODE") or "")
        label = f"{p.get('COMPANY_NAME', '')} — {p.get('LOCALITY', '')}".strip(" —")
        if "PLP" in prod or "PPR" in prod:
            add("pulp", label, p["LONGITUDE"], p["LATITUDE"], p.get("EST_AN_CAP_000_TONNES") or None, "Pulp and paper")
        elif "LBR" in prod and (p.get("EST_AN_CAP_MLN_BOARD_FT") or 0) >= 100:
            add("sawmill", label, p["LONGITUDE"], p["LATITUDE"], round(p["EST_AN_CAP_MLN_BOARD_FT"]), "Lumber")
    wx, wy = [], []
    for f in feats("wells"):
        p = f["properties"]
        if p.get("BORE_FLUID_TYPE") == "GAS" and p.get("WELL_ACTIVITY") == "ACT" and f.get("geometry"):
            c = f["geometry"]["coordinates"]
            wx.append(c[0])
            wy.append(c[1])
    if wx:
        x, y = world.xy(np.array(wx), np.array(wy))  # WFS geometry is BC Albers
        cells = grid.cell_at(x, y)
        uniq, counts = np.unique(cells[cells >= 0], return_counts=True)
        for c, k in zip(uniq, counts):
            if k >= 40:
                add("gas", "Montney gas wells", 0, 0, int(k), f"{k} active gas wells in this hex", km=(grid.cx[c], grid.cy[c]))

    def summarise(sub):
        out = {}
        for ty in RESOURCE_TYPES:
            rows = [i for i in sub if i["type"] == ty["id"]]
            if rows:
                vals = [i["value"] for i in rows if i["value"] is not None]
                out[ty["id"]] = {"count": len(rows), "value": sum(vals) if vals else None, "unit": ty["unit"]}
        return out

    national = summarise(items)
    for ty in RESOURCE_TYPES:
        national.setdefault(ty["id"], {"count": 0, "value": None if not ty["unit"] else 0, "unit": ty["unit"]})
    summary = {"note": "Totals of the mapped sites only: each type has a size threshold (see its description), so these are not a district's or the province's full capacity or output.",
               "national": national, "states": {a: summarise([i for i in items if i["state"] == a]) for a in sorted({i["state"] for i in items})}}
    counts = {ty["id"]: national[ty["id"]]["count"] for ty in RESOURCE_TYPES}
    print(f"resources: {len(items)} items {counts}")
    write_json("resources", {"types": RESOURCE_TYPES, "items": items, "summary": summary})
    return items


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    wj = json.loads((OUT / "world.json").read_text())
    cities = json.loads((OUT / "cities.json").read_text())
    lenses(grid, w, wj, S.sdmx("profile_csd"))
    items = resources(world, grid, w, wj, cities)

    # regional districts' energy, from the mapped sites
    states = json.loads((OUT / "states.json").read_text())
    mw_types = [t["id"] for t in RESOURCE_TYPES if t["unit"] == "MW"]
    for s in states:
        mine = [i for i in items if i["state"] == s["abbr"]]
        by = {t: sum(i["value"] or 0 for i in mine if i["type"] == t) for t in mw_types}
        s["energy"] = {"unit": "MW", "total": sum(by.values()), "by_type": by, "sites": {t: sum(1 for i in mine if i["type"] == t) for t in mw_types},
                       "note": "Only the mapped sites in this district (each type has a size threshold), not its total generating capacity."}
    write_json("states", states)

    used = {"census_profile": "Cities, regional districts, the province and the people lenses", "census_boundaries": "Regional districts and census subdivisions on the hexes",
            "bc_coast": "Land and sea", "gdp_cma": "Gold (GDP)", "etopo": "Elevation, hills and mountains, sea depth", "landcover": "Land cover and the land lenses",
            "natural_earth": "Neighbouring land and rivers", "nacei": "Power plants", "minfile": "Mines", "mills": "Sawmills and pulp mills",
            "bcer_wells": "Gas fields", "fwa": "Lakes", "dra": "Roads", "airports": "Airports", "parks": "Wonders: parks",
            "osm_military": "Military: defence sites and training areas", "caf_census": "Military: serving members and Veterans",
            "cfaf": "Trade routes"}
    write_json("sources", [{"id": s["id"], "title": s["title"], "publisher": s["publisher"], "homepage": s["url"], "license": s["license"],
                            "description": s["description"], "used_for": used[s["id"]], "vintage": "", "files": []}
                           for s in S.SOURCES if s["id"] in used])


if __name__ == "__main__":
    build()
