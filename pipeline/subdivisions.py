"""counties.json in usaciv's data contract, for BC's 751 census subdivisions (municipalities, electoral areas,
reserves), plus the lenses built from the same figures: low income, commute time, religion and largest tradition.

Also adds the district-level (regional district) and provincial values the advisors roll up, so the People,
Prosperity, Knowledge and Culture advisors and the Explorer have their table.
"""

from __future__ import annotations

import json

import numpy as np

from common import OUT, WORK, World, clean, write_json
from hexgrid import HexGrid
import people
import sources as S

# Religious groups for the "largest tradition" lens (among residents with a religion), in display order. Ids are new for BC (usaciv's are U.S. ones).
TRADITIONS = [
    ("catholic", "Catholic", "#c9a43a", "Catholic.", ["catholic"]),
    ("protestant", "Protestant & other Christian", "#4a86d6", "Christian, other than Catholic, Orthodox, Latter Day Saints and Jehovah's Witnesses.",
     ["christian", "-catholic", "-orthodox", "-lds", "-jw"]),
    ("orthodox", "Christian Orthodox", "#8a6ac9", "Christian Orthodox.", ["orthodox"]),
    ("sikh", "Sikh", "#e8873a", "Sikh.", ["sikh"]),
    ("buddhist", "Buddhist", "#d6c04a", "Buddhist.", ["buddhist"]),
    ("hindu", "Hindu", "#d9534f", "Hindu.", ["hindu"]),
    ("muslim", "Muslim", "#3f9c62", "Muslim.", ["muslim"]),
    ("jewish", "Jewish", "#5fa8e0", "Jewish.", ["jewish"]),
    ("other", "Other faiths", "#a8836a", "Latter Day Saints, Jehovah's Witnesses, traditional Indigenous spirituality and other religions.",
     ["lds", "jw", "indigenous_spirit", "other_rel"]),
]
FAITH_NOTE = ("The census asks each person's religious affiliation, whatever their practice; it is not attendance or belief. "
              "2021 Census, 25% sample: figures for small places are rough or suppressed.")

COLUMNS = [
    # key, label, format, unit, higher_is, source, description
    ("geoid", "Code", "text", None, "neutral", "census_boundaries", "Census subdivision code."),
    ("name", "Name", "text", None, "neutral", "census_boundaries", "Census subdivision: a municipality, regional district electoral area, Indian reserve or other area."),
    ("state", "District", "text", None, "neutral", "census_boundaries", "The regional district it lies in."),
    ("population", "Population", "int", "people", "neutral", "census_profile", "Residents, 2021 Census."),
    ("land_km2", "Land area", "km2", "km²", "neutral", "census_profile", "Land area in square kilometres (2021 Census)."),
    ("density", "Density", "float", "people / km²", "neutral", "census_profile", "Residents ÷ land area."),
    ("income", "Income", "usd", "median household income, $", "good", "census_profile", "Median total income of households in 2020 (2021 Census)."),
    ("home_value", "Home value", "usd", "average home value, $", "neutral", "census_profile", "Average value of owner-occupied dwellings (2021 Census)."),
    ("poverty", "Low income", "pct", "share of residents", "bad", "census_profile",
     "Share of residents in low income by the Low-income measure, after tax (LIM-AT), 2020 incomes. Canada has no official poverty line; LIM-AT is the census's standard measure. 2020 incomes include pandemic benefits, which lowered it."),
    ("median_age", "Median age", "years", "years", "neutral", "census_profile", "Median age of residents (2021 Census)."),
    ("foreign_born", "Immigrants", "pct", "share of residents", "neutral", "census_profile", "Share of residents in private households who are immigrants."),
    ("bachelors", "Degrees", "pct", "adults 25–64", "good", "census_profile", "Share of people aged 25 to 64 with a bachelor's degree or higher."),
    ("commute", "Commute", "minutes", "minutes, one way (estimate)", "bad", "census_profile",
     "Average one-way commute, estimated from the census's duration bands (midpoints 7.5, 22, 37, 52 and 70 minutes), for people commuting to a usual place of work."),
    ("homeownership", "Homeowners", "pct", "occupied homes", "neutral", "census_profile", "Share of private households that own their home."),
    ("forest", "Forest", "pct", "share of land", "neutral", "landcover", "Share of the subdivision's land under forest, averaged over its hexes (2020 Land Cover of Canada)."),
    ("crop", "Cropland", "pct", "share of land", "neutral", "landcover", "Share of land under cropland, averaged over its hexes."),
    ("pasture", "Pasture", "pct", "share of land", "neutral", "landcover", "Not separated from cropland in the Canadian land cover: always zero."),
    ("developed", "Built-up", "pct", "share of land", "neutral", "landcover", "Share of land that is urban and built-up, averaged over its hexes."),
    ("cbsa", "City", "text", None, "neutral", "census_profile", "The city on the map, when the subdivision is one."),
    ("cell", "Hex", "int", None, "neutral", "census_boundaries", "A representative hex: the BC land hex nearest the subdivision's centre."),
    ("faith", "With a religion", "float", "per 100 residents", "neutral", "census_profile",
     "Residents who report a religion, per 100 residents in private households (2021 Census). " + FAITH_NOTE),
    ("faith_tradition", "Largest tradition", "text", None, "neutral", "census_profile",
     "Among residents who report a religion, the group reported by the most. Most British Columbians report none (see Faith), so this is a plurality of a minority in many places. " + FAITH_NOTE),
]


def tradition_counts(r):
    def v(k):
        x = clean(r.get(k[1:] if k.startswith("-") else k))
        return None if x is None else (-float(x) if k.startswith("-") else float(x))

    out = {}
    for tid, _, _, _, lines in TRADITIONS:
        vals = [v(k) for k in lines]
        out[tid] = None if any(x is None for x in vals) else max(0.0, sum(vals))
    return out


def faith_of(r):
    total = clean(r.get("rel_total"))
    none = clean(r.get("no_religion"))
    if not total or none is None:
        return None, None
    counts = tradition_counts(r)
    have = {k: x for k, x in counts.items() if x is not None and x > 0}
    largest = max(have, key=have.get) if have else None
    return round(100 * (total - none) / total, 1), largest


def commute_of(r):
    bands = [("dur_lt15", 7.5), ("dur_15_29", 22.0), ("dur_30_44", 37.0), ("dur_45_59", 52.0), ("dur_60", 70.0)]
    vals = [(clean(r.get(k)), m) for k, m in bands]
    tot = sum(x for x, _ in vals if x)
    if any(x is None for x, _ in vals) or not tot:
        return None
    return round(sum(x * m for x, m in vals) / tot, 1)


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    wj = json.loads((OUT / "world.json").read_text())
    county, bc_land, cover = w["county"], w["bc_land"], w["cover"]
    abbr = [s["abbr"] for s in wj["states"]]
    city_ids = {c["id"] for c in json.loads((OUT / "cities.json").read_text())}

    p_csd, extra = S.sdmx("profile_csd"), S.sdmx("extra_csd", S.EXTRA)
    from raster import read_wfs
    csds = read_wfs("census_subdivisions")
    csds["uid"] = csds["CENSUS_SUBDIVISION_ID"].astype(str)
    csds = csds.set_index("uid")
    cd_index = {s["fips"]: i for i, s in enumerate(wj["states"])}
    land = np.nonzero(bc_land)[0]

    rows = []
    for i, c in enumerate(wj["counties"]):
        u = c["geoid"]
        r = p_csd.loc[u] if u in p_csd.index else None
        e = extra.loc[u].to_dict() if u in extra.index else {}
        f = people.econ(r, None) if r is not None else {}
        geo = csds.loc[u]
        cells = np.nonzero(bc_land & (county == i))[0]
        if len(cells):
            cell = int(cells[0])
        else:
            pt = geo.geometry.representative_point()
            x, y = world.xy(pt.x, pt.y)
            cell = int(land[np.argmin((grid.cx[land] - x) ** 2 + (grid.cy[land] - y) ** 2)])
        covered = cells[cover[cells] > 0] if len(cells) else cells
        share = lambda k: round(float(w["pct_" + k][covered].mean()) / 100, 3) if len(covered) else None
        pop, area = f.get("population"), f.get("land_km2")
        faith, trad = faith_of(e)
        lim = clean(e.get("lim_at"))
        rows.append([u, c["name"], abbr[cd_index[str(geo["CENSUS_DIVISION_ID"])]], pop, area,
                     round(pop / area, 1) if pop and area else None, f.get("median_income"), f.get("home_value"),
                     round(lim / 100, 4) if lim is not None else None, f.get("median_age"), f.get("foreign_born"), f.get("bachelors"),
                     commute_of(e), f.get("homeownership"), share("forest"), share("crop"), 0.0 if len(covered) else None, share("developed"),
                     u if u in city_ids else None, cell, faith, trad])

    fields = [{"key": k, "label": l, "format": fm, "unit": un, "higher_is": hi, "source": src, "description": d} for k, l, fm, un, hi, src, d in COLUMNS]
    write_json("counties", {"vintage": "2021 Census", "fields": fields, "columns": [c[0] for c in COLUMNS], "rows": rows})
    filled = {c[0]: sum(1 for r in rows if r[j] is not None) for j, c in enumerate(COLUMNS)}
    print(f"subdivisions: {len(rows)} rows; filled {filled}")

    # --- lenses from the same figures -------------------------------------------------------------------------------
    lens_file = json.loads((OUT / "lenses.json").read_text())
    n = grid.size
    col = {c[0]: j for j, c in enumerate(COLUMNS)}

    def per_cell(key):
        vals: list = [None] * n
        for k in np.nonzero(bc_land & (county >= 0))[0]:
            vals[k] = rows[county[k]][col[key]]
        return vals

    def domain(vals, scale="linear"):
        have = np.array([v for v in vals if v is not None], dtype=float)
        lo, hi = np.percentile(have, [2, 98])
        return [float(f"{lo:.3g}"), float(f"{max(hi, lo + 1e-6):.3g}")]

    tcat = [{"id": t, "name": nm, "color": colr, "description": d} for t, nm, colr, d, _ in TRADITIONS]
    tidx = {t["id"]: k for k, t in enumerate(tcat)}
    new = [
        {"id": "poverty", "group": "prosperity", "name": "Low income", "icon": "l-poverty", "emoji": "🪙", "unit": "share of residents, LIM-AT",
         "format": "pct", "scale": "linear", "higher_is": "bad", "ramp": ["#fff5e6", "#f6c98a", "#e8913f", "#c85a2a", "#8a2a1a", "#3e0d08"],
         "source": "census_profile", "values": per_cell("poverty"), "description": COLUMNS[col["poverty"]][6]},
        {"id": "commute", "group": "life", "name": "Commute", "icon": "l-commute", "emoji": "🚗", "unit": "minutes, one way (estimate)",
         "format": "minutes", "scale": "linear", "higher_is": "bad", "ramp": ["#e8f6f3", "#a9dcd0", "#5fb8a8", "#2f8a80", "#165a5a", "#08302f"],
         "source": "census_profile", "values": per_cell("commute"), "description": COLUMNS[col["commute"]][6]},
        {"id": "faith", "group": "faith", "name": "Faith", "icon": "l-faith", "emoji": "🕍", "unit": "residents with a religion, per 100",
         "format": "float", "scale": "linear", "higher_is": "neutral", "ramp": ["#1a1430", "#3a2a6a", "#6a4a9a", "#a07ac0", "#d4b8e0", "#f8f0fa"],
         "source": "census_profile", "values": per_cell("faith"), "domain": [0, 100], "description": COLUMNS[col["faith"]][6], "note": FAITH_NOTE},
        {"id": "faith_tradition", "group": "faith", "name": "Largest tradition", "icon": "l-faith-tradition", "emoji": "⛪", "unit": "religious group",
         "format": "category", "scale": "linear", "higher_is": "neutral", "categories": tcat, "ramp": [t["color"] for t in tcat],
         "domain": [0, len(tcat) - 1], "source": "census_profile",
         "values": [tidx[v] if v is not None else None for v in per_cell("faith_tradition")],
         "description": COLUMNS[col["faith_tradition"]][6], "note": FAITH_NOTE},
    ]
    for l in new:
        l.setdefault("domain", domain(l["values"]))
        l["description"] += " Each hex takes the figure of the census subdivision covering most of it."
    keep = [l for l in lens_file["lenses"] if l["id"] not in {x["id"] for x in new}]
    lens_file["lenses"] = keep + new
    groups = {g["id"] for g in lens_file["groups"]}
    if "faith" not in groups:
        lens_file["groups"].insert(len(lens_file["groups"]) - 1, {"id": "faith", "name": "Faith"})
    write_json("lenses", lens_file)
    trads = {}
    for r in rows:
        if r[col["faith_tradition"]]:
            trads[r[col["faith_tradition"]]] = trads.get(r[col["faith_tradition"]], 0) + (r[col["population"]] or 0)
    print(f"subdivisions: residents by largest tradition of their subdivision {trads}")


if __name__ == "__main__":
    build()
