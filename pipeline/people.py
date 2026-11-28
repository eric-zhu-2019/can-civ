"""cities.json, states.json and nation.json in usaciv's data contract, for British Columbia.

  nation  British Columbia
  states  the 29 regional districts (census divisions)
  cities  incorporated municipalities of MIN_POP or more people (2021 Census), one hex each where possible

Figures come from the 2021 Census Profile (StatCan SDMX API). GDP is published only for BC's seven metros
(table 36-10-0468): a municipality's GDP is its share of its metro's labour force, and everywhere else the
rest of BC's GDP is shared by labour force. Those are estimates and are marked as such.
"""

from __future__ import annotations

import io
import json
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd

from common import CRS, WORK, World, clean, write_json
from hexgrid import HexGrid, to_map
from raster import read_wfs
import sources as S

MIN_POP = 5000
MUNI_TYPES = {"CY": "City", "DM": "District", "T": "Town", "VL": "Village", "IM": "Island municipality", "RGM": "Regional municipality"}
YEAR = 2021
GROWTH_YEARS = [2016, 2021]

YIELDS = [
    {"key": "food", "icon": "y-food", "emoji": "🌾", "label": "Food", "color": "#7fbf3f", "unit": "workers", "industries": ["agriculture"],
     "description": "Labour force in agriculture, forestry, fishing & hunting (NAICS 11), counted where they live (2021 Census)."},
    {"key": "production", "icon": "y-production", "emoji": "⚙️", "label": "Production", "color": "#d9823b", "unit": "workers",
     "industries": ["manufacturing", "construction", "mining"],
     "description": "Labour force in manufacturing, construction and mining, quarrying & oil and gas (NAICS 31-33, 23, 21), counted where they live (2021 Census)."},
    {"key": "gold", "icon": "y-gold", "emoji": "💰", "label": "Gold", "color": "#f2c94c", "unit": "usd", "industries": [],
     "description": "Gross domestic product per year in current Canadian dollars. Statistics Canada publishes it for BC's seven metros (table 36-10-0468); a municipality's figure is its share of its metro's labour force, and outside the metros the rest of BC's GDP is shared by labour force. All but the provincial total are estimates."},
    {"key": "science", "icon": "y-science", "emoji": "🔬", "label": "Science", "color": "#4fa3e0", "unit": "workers", "industries": ["professional", "information"],
     "description": "Labour force in professional, scientific & technical services and in information & culture (NAICS 54, 51), counted where they live (2021 Census)."},
    {"key": "culture", "icon": "y-culture", "emoji": "🎭", "label": "Culture", "color": "#b07ce0", "unit": "workers", "industries": ["arts"],
     "description": "Labour force in arts, entertainment & recreation (NAICS 71), counted where they live (2021 Census)."},
]


def num(v):
    v = clean(v)
    return None if v is None else float(v)


def frac(a, b):
    a, b = num(a), num(b)
    return None if a is None or not b else round(a / b, 4)


def econ(r: pd.Series, gdp: float | None) -> dict:
    """The economic fields shared by cities, states and the nation."""
    g = lambda k: num(r.get(k))
    jobs = {key: (int(g("ind_" + key)) if g("ind_" + key) is not None else None) for key, _, _ in S.NAICS}
    j = lambda k: jobs.get(k) or 0
    pop, p16 = g("pop2021"), g("pop2016")
    lf, unemployed = g("lf"), g("unemployed")
    growth = round(pop / p16 - 1, 4) if pop and p16 else None
    if growth is not None and abs(growth) > 0.6:
        growth = None  # boundary changes, not real growth
    return {
        "population": int(pop) if pop is not None else None,
        "employed": int(lf - (unemployed or 0)) if lf is not None else None,
        "yields": {"food": j("agriculture"), "production": j("manufacturing") + j("construction") + j("mining"),
                   "gold": round(gdp) if gdp else None, "science": j("professional") + j("information"), "culture": j("arts")},
        "jobs": jobs,
        "median_income": g("median_hh_income"), "median_rent": g("rent_median"), "home_value": g("dwelling_avg"),
        "unemployment": round(g("unemp_rate") / 100, 4) if g("unemp_rate") is not None else None,
        "rent_burden": None,
        "gdp": round(gdp) if gdp else None, "gdp_year": None, "gdp_by_industry": None, "gdp_undisclosed": None, "gdp_estimated": None,
        "growth": growth, "growth_years": GROWTH_YEARS,
        # extras used by lenses and tables
        "median_age": g("median_age"), "foreign_born": frac(r.get("imm"), r.get("imm_total")),
        "bachelors": frac(r.get("edu2564_bach"), r.get("edu2564_total")), "homeownership": frac(r.get("owner"), r.get("tenure_total")),
        "indigenous": frac(r.get("indig"), r.get("indig_total")), "land_km2": g("land_km2"), "labour_force": int(lf) if lf is not None else None,
    }


def statcan_zip(key: str) -> pd.DataFrame:
    with zipfile.ZipFile(S.RAW / S.FILES[key]["file"]) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv") and "MetaData" not in n)
        return pd.read_csv(io.BytesIO(z.read(name)), encoding="utf-8-sig", low_memory=False)


def gdp_tables():
    df = statcan_zip("gdp_cma")
    year = int(df["REF_DATE"].max())
    d = df[df["REF_DATE"] == year]
    cma = d[d["GEO"].str.endswith(", British Columbia") & d["DGUID"].astype(str).str.contains("S0503")]
    by_cma = {str(dg)[-3:]: float(v) * 1e6 for dg, v in zip(cma["DGUID"], cma["VALUE"]) if pd.notna(v)}
    bc = d[d["GEO"] == "British Columbia"]["VALUE"]
    return by_cma, year, float(bc.iloc[0]) * 1e6


def rank_all(rows: list[dict], keys):
    for key, get in keys.items():
        have = [r for r in rows if get(r) is not None]
        have.sort(key=lambda r: (-get(r), -(r["population"] or 0)))
        for n, r in enumerate(have, 1):
            r["ranks"][key] = n
        for r in rows:
            r["ranks"].setdefault(key, None)


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    owner, county, bc_land = w["owner"], w["county"], w["bc_land"]
    wj = json.loads((S.RAW.parent / "web" / "data" / "world.json").read_text())
    abbr = {s["fips"]: s["abbr"] for s in wj["states"]}
    csd_order = [c["geoid"] for c in wj["counties"]]
    cd_order = [s["fips"] for s in wj["states"]]
    csd_idx = {u: i for i, u in enumerate(csd_order)}

    csds = read_wfs("census_subdivisions")
    csds["uid"] = csds["CENSUS_SUBDIVISION_ID"].astype(str)
    csds = csds.set_index("uid")
    p_csd, p_cd, p_pr = S.sdmx("profile_csd"), S.sdmx("profile_cd"), S.sdmx("profile_pr")
    gdp_cma, gdp_year, gdp_bc = gdp_tables()

    # --- GDP shares ---------------------------------------------------------------------------------------------
    cma_of = dict(zip(csds.index, csds["CENSUS_METRO_AREA_ID"].astype("string").fillna("").str.replace(r"\.0$", "", regex=True).str.zfill(3)))
    cma_name = dict(zip(csds["CENSUS_METRO_AREA_ID"].astype("string").fillna("").str.replace(r"\.0$", "", regex=True).str.zfill(3), csds["CENSUS_METRO_AREA_NAME"]))
    lf = {u: num(p_csd["lf"].get(u)) or 0.0 for u in csd_order}
    cma_lf: dict[str, float] = {}
    for u, v in lf.items():
        if cma_of.get(u) in gdp_cma:
            cma_lf[cma_of[u]] = cma_lf.get(cma_of[u], 0.0) + v
    bc_lf = num(p_pr.loc["59"].get("lf"))
    rest_gdp, rest_lf = gdp_bc - sum(gdp_cma.values()), bc_lf - sum(cma_lf.values())
    csd_gdp = {u: (gdp_cma[cma_of[u]] * v / cma_lf[cma_of[u]] if cma_of.get(u) in gdp_cma and cma_lf.get(cma_of[u]) else rest_gdp * v / rest_lf)
               for u, v in lf.items()}

    # --- population centre of each municipality (from dissemination-block points) -----------------------------------
    blocks = json.loads(S.path("dissemination_blocks").read_text())["features"]
    da_pop = pd.read_csv(S.path("profile_da"), dtype={"ALT_GEO_CODE": str}, usecols=["ALT_GEO_CODE", "CHARACTERISTIC", "OBS_VALUE"])
    da_pop = da_pop[da_pop["CHARACTERISTIC"] == 1].set_index("ALT_GEO_CODE")["OBS_VALUE"]
    bl = pd.DataFrame([(str(f["properties"]["DISSEMINATION_AREA_ID"]), f["properties"]["REP_PNT_LONGITUDE"], f["properties"]["REP_PNT_LATITUDE"]) for f in blocks],
                      columns=["da", "lon", "lat"]).dropna()
    bl["pop"] = bl["da"].map(da_pop).fillna(0) / bl.groupby("da")["da"].transform("size")
    pts = gpd.GeoDataFrame(bl, geometry=gpd.points_from_xy(bl["lon"], bl["lat"]), crs="EPSG:4326").to_crs(CRS)
    px, py = world.xy(pts.geometry.x.to_numpy(), pts.geometry.y.to_numpy())
    cell_pop = np.bincount(grid.cell_at(px, py).clip(0), weights=bl["pop"].to_numpy(), minlength=grid.size)

    # --- cities --------------------------------------------------------------------------------------------------
    cand = []
    for u in csd_order:
        r = csds.loc[u]
        code = str(r.get("CENSUS_SUBDIVISION_TYPE_CODE", ""))
        if code in MUNI_TYPES and u in p_csd.index and (num(p_csd.loc[u].get("pop2021")) or 0) >= MIN_POP:
            cand.append((u, code))
    joined = gpd.sjoin(pts, csds.loc[[u for u, _ in cand], ["geometry"]], predicate="within", how="inner")
    centres = {}
    for u, grp in joined.groupby(joined.columns[-1]):
        wgt = grp["pop"].to_numpy()
        if wgt.sum() > 0:
            centres[u] = (float((grp.geometry.x * wgt).sum() / wgt.sum()), float((grp.geometry.y * wgt).sum() / wgt.sum()))
    names = [str(csds.loc[u]["CENSUS_SUBDIVISION_NAME"]) for u, _ in cand]
    cities, taken = [], set()
    order = sorted(range(len(cand)), key=lambda i: -(num(p_csd.loc[cand[i][0]].get("pop2021")) or 0))
    dropped = []
    for i in order:
        u, code = cand[i]
        r = csds.loc[u]
        e, n = centres.get(u) or (r.geometry.representative_point().x, r.geometry.representative_point().y)
        x, y = (float(v) for v in world.xy(e, n))
        # the nearest free BC land hex, within about two hexes
        land = np.nonzero(bc_land)[0]
        d = (grid.cx[land] - x) ** 2 + (grid.cy[land] - y) ** 2
        cell = next((int(c) for c in land[np.argsort(d)[:19]] if int(c) not in taken and d[np.where(land == c)[0][0]] <= (2.2 * grid.r * 1.74) ** 2), None)
        name = names[i]
        kind = MUNI_TYPES[code]
        if names.count(name) > 1:  # Langley and North Vancouver are each a City and a District (Langley's is a Township)
            name = f"{name} {'Township' if kind == 'District' and name == 'Langley' else kind}"
        if cell is None:
            dropped.append(name)
            continue
        taken.add(cell)
        f = econ(p_csd.loc[u], csd_gdp.get(u))
        f["gdp_year"] = gdp_year
        f["gdp_estimated"] = ["all"]
        idx = csd_idx[u]
        fp = sorted(set(np.nonzero(bc_land & (county == idx))[0].tolist()) | {cell})
        metro = cma_of.get(u, "")
        metro_name = str(cma_name.get(metro, "")).replace(" - ", "–") if metro and metro != "000" else ""
        full = f"{name}, {kind}" + (f" · {'Metro ' if metro in gdp_cma else ''}{metro_name}" if metro_name and metro_name != name else "")
        district = str(r["CENSUS_DIVISION_ID"])
        cities.append({"id": u, "name": name, "full": full, "states": [abbr[district]], "metro": f["population"] >= 50000,
                       "capital": name == "Victoria", "x": round(float(to_map(x)), 1), "y": round(float(to_map(y)), 1), "cell": cell,
                       **f, "counties": [u], "footprint": fp, "pop_series": None, "ranks": {}, "peers": [],
                       "kind": kind, "metro_area": metro_name or None})
    cities.sort(key=lambda c: -c["population"])
    rank_all(cities, {"population": lambda c: c["population"], "gdp": lambda c: c["gdp"],
                      "gdp_per_capita": lambda c: c["gdp"] / c["population"] if c["gdp"] and c["population"] else None,
                      "growth": lambda c: c["growth"], **{k: (lambda c, k=k: c["yields"][k]) for k in ("food", "production", "gold", "science", "culture")}})
    for c in cities:
        others = sorted((o for o in cities if o is not c), key=lambda o: abs(np.log(o["population"] / c["population"])))
        c["peers"] = [o["id"] for o in others[:5]]
    print(f"people: {len(cities)} cities; no free hex for {dropped or 'none'}")

    # --- regional districts ("states") ------------------------------------------------------------------------------
    cds = read_wfs("census_divisions")
    cd_name = dict(zip(cds["CENSUS_DIVISION_ID"].astype(str), cds["CENSUS_DIVISION_NAME"].astype(str)))
    states = []
    pct_keys = ["forest", "crop", "pasture", "grass", "shrub", "wetland", "developed"]
    for si, u in enumerate(cd_order):
        gdp = sum(v for c, v in csd_gdp.items() if str(csds.loc[c]["CENSUS_DIVISION_ID"]) == u)
        f = econ(p_cd.loc[u], gdp)
        f["gdp_year"] = gdp_year
        f["gdp_estimated"] = ["all"]
        cells = np.nonzero(owner == si)[0]
        label, land = None, None
        if len(cells):
            label = {"x": round(float(to_map(grid.cx[cells].mean())), 1), "y": round(float(to_map(grid.cy[cells].mean())), 1), "angle": 0.0,
                     "size": round(float(np.clip(3.6 * np.sqrt(len(cells)), 14, 70)), 1)}
            covered = cells[w["cover"][cells] > 0]
            if len(covered):
                land = {k: round(float(w["pct_" + k][covered].mean()) / 100, 3) for k in pct_keys}
        states.append({"fips": u, "abbr": abbr[u], "name": cd_name[u], **f, "ranks": {}, "label": label, "land": land, "energy": None})
    rank_all(states, {k: (lambda s, k=k: s["yields"][k]) for k in ("food", "production", "gold", "science", "culture")})

    nation = econ(p_pr.loc["59"], gdp_bc)
    nation["gdp_year"] = gdp_year
    write_json("cities", cities)
    write_json("states", states)
    write_json("nation", {"vintage": "2021 Census", "year": YEAR, "gdp_vintage": f"Statistics Canada 36-10-0468, {gdp_year}",
                          "nation": nation, "yields": YIELDS, "industries": {k: label for k, _, label in S.NAICS}})
    np.save(WORK / "cell_pop.npy", cell_pop)
    print(f"people: BC {nation['population']:,}; {len(states)} regional districts")


if __name__ == "__main__":
    build()
