"""Crime lenses: Statistics Canada's crime severity index (overall and violent) for the police service of each hex.

Each hex in a municipality with its own police service (an independent department or an RCMP municipal unit) takes
that service's index. Every other hex (electoral areas, reserves, and the small towns policed under the provincial
contract) takes the rural index of the RCMP detachment whose jurisdiction holds the hex centre; where a jurisdiction
has several rural units, the hex takes the one whose namesake place is nearest. Hexes whose service has no published
index (suppressed for small populations) stay blank.
"""

from __future__ import annotations

import json
import re
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd

import sources as S
from common import OUT, WORK, World, write_json
from hexgrid import HexGrid
from raster import read_wfs

# Police services named differently from their census subdivision: StatCan service name → CSD geoid.
MUNICIPAL_ALIAS = {
    "north vancouver city": "5915051", "north vancouver district": "5915046",
    "langley city": "5915002", "langley township": "5915001",
    "esquimalt division": "5917040", "metchosin district": "5917042", "kent": "5909032",
}
# Jurisdiction labels (BC police boundaries) → the rural units in the StatCan table that police them.
RURAL_ALIAS = {
    "boundary regional": ["boundary/grand forks", "boundary/midway"],
    "central kootenay": ["nelson", "kaslo", "slocan lake", "salmo", "nakusp", "castlegar"],
    "elk valley": ["fernie", "sparwood", "elkford"],
    "golden": ["golden/field"],
    "keremeos": ["south okanagan-keremeos"],
    "south okanagan": ["south okanagan/oliver", "south okanagan/osoyoos", "penticton"],
    "north okanagan": ["vernon", "lumby", "armstrong", "enderby", "falkland"],
    "north okanangan rural": ["vernon", "lumby", "armstrong", "enderby", "falkland"],
    "quesnel / wells": ["quesnel", "wells"],
    "trail": ["trail and greater district", "rossland", "fruitvale"],
    "whistler pemberton": ["pemberton", "whistler"],
    "upper fraser valley": ["chilliwack", "agassiz", "hope", "boston bar"],
    "westshore": ["west shore"],
    "salt spring island": ["saltspring island"],
    "outer gulf islands": ["outer gulf islands"],
    "fort st. james": ["fort st james"],
    "tsay-keh": ["tsay keh dene"],
    "ubc": ["university"],
    "lillooet": ["lillooet"],
    "langley": ["langley"],
    "ridge meadows": ["ridge meadows"],
    "kitimat": ["kitimat"],
    "kamloops": ["t'kumlups"],
    "north cowichan": ["duncan"],
}


def norm(s: str) -> str:
    s = s.lower().replace(".", "").replace("  ", " ").strip()
    return re.sub(r"\s+police$", "", s)


def read_csi():
    """Latest year's index by police service: {(name, kind): (csi, violent)} with kind 'municipal' or 'rural'."""
    with zipfile.ZipFile(S.path("crime_csi")) as z, z.open("35100063.csv") as f:
        d = pd.read_csv(f, usecols=["REF_DATE", "GEO", "Statistics", "VALUE"])
    year = int(d["REF_DATE"].max())
    d = d[(d["REF_DATE"] == year) & d["Statistics"].isin(["Crime severity index", "Violent crime severity index"])]
    wide = d.pivot_table(index="GEO", columns="Statistics", values="VALUE", aggfunc="first")
    out: dict[tuple[str, str], tuple[float, float | None]] = {}
    province = None
    for geo, r in wide.iterrows():
        csi, vio = r.get("Crime severity index"), r.get("Violent crime severity index")
        if geo.startswith("British Columbia ["):
            province = (float(csi), float(vio))
            continue
        m = re.match(r"(.+?), British Columbia(.*)\[\d+\]$", geo)
        if not m or not np.isfinite(csi):
            continue
        name, rest = norm(m.group(1)), m.group(2)
        kind = "rural" if "rural" in rest else "municipal" if "municipal" in rest else None
        if kind is None:
            continue
        key = (name, kind)
        # A city served by both an independent department and an RCMP unit in the same year (Surrey's transition):
        # the independent department's figure wins.
        if key in out and "Royal Canadian Mounted Police" in rest:
            continue
        out[key] = (round(float(csi), 1), round(float(vio), 1) if np.isfinite(vio) else None)
    return year, province, out


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    wj = json.loads((OUT / "world.json").read_text())
    county, bc = w["county"], w["bc_land"]
    csds = wj["counties"]
    year, province, csi = read_csi()

    # municipal services → CSD index
    by_geoid = {c["geoid"]: i for i, c in enumerate(csds)}
    by_name: dict[str, list[int]] = {}
    for i, c in enumerate(csds):
        by_name.setdefault(norm(c["name"]), []).append(i)
    muni: dict[int, tuple[str, tuple]] = {}
    for (name, kind), v in csi.items():
        if kind != "municipal":
            continue
        idx = [by_geoid[MUNICIPAL_ALIAS[name]]] if name in MUNICIPAL_ALIAS else by_name.get(name, [])
        idx = [i for i in idx if csds[i]["geoid"][4:5] != "8"]  # never a reserve (CSD codes 8xx) of the same name
        for i in idx[:1]:
            muni[i] = (name, v)

    # rural units: where their namesake place is (the first hex of the CSD of that name), for the nearest-unit pick
    counties_rows = json.loads((OUT / "counties.json").read_text())
    cell_of = {r[0]: r[counties_rows["columns"].index("cell")] for r in counties_rows["rows"]}
    rural = {name: v for (name, kind), v in csi.items() if kind == "rural"}

    def home(name):
        base = name.split("/")[-1].replace(" and greater district", "").replace("-keremeos", "")
        for cand in (base, name.split("/")[0]):
            for i in by_name.get(norm(cand), []):
                c = cell_of.get(csds[i]["geoid"])
                if c is not None:
                    return grid.cx[c], grid.cy[c]
        return None

    # jurisdiction of each BC land hex centre
    pj = read_wfs("police_jurisdictions")
    land = np.nonzero(bc)[0]
    e, n = world.en(grid.cx[land], grid.cy[land])
    pts = gpd.GeoDataFrame({"cell": land}, geometry=gpd.points_from_xy(e, n), crs=pj.crs)
    hit = gpd.sjoin(pts, pj[["JURISDICTION_LABEL", "geometry"]], predicate="within", how="left").drop_duplicates("cell")
    label = dict(zip(hit["cell"], hit["JURISDICTION_LABEL"].fillna("")))

    units_of: dict[str, list[tuple[str, tuple, tuple | None]]] = {}
    unmatched = set()
    for lab in sorted(set(label.values()) - {""}):
        names = RURAL_ALIAS.get(norm(lab), [norm(lab)])
        units = [(nm, rural[nm], home(nm)) for nm in names if nm in rural]
        if units:
            units_of[lab] = units
        else:
            unmatched.add(lab)

    vals_all: list = [None] * grid.size
    vals_vio: list = [None] * grid.size
    service: list = [None] * grid.size
    for c in land:
        k = int(county[c])
        if k in muni:
            nm, v = muni[k]
            service[c] = f"{nm} (municipal)"
        else:
            units = units_of.get(label.get(c, ""))
            if not units:
                continue
            if len(units) > 1:
                x, y = grid.cx[c], grid.cy[c]
                units = sorted(units, key=lambda u: (u[2] is None, (u[2][0] - x) ** 2 + (u[2][1] - y) ** 2 if u[2] else 0))
            nm, v, _ = units[0]
            service[c] = f"{nm} (rural)"
        vals_all[c], vals_vio[c] = v

    filled = sum(v is not None for v in vals_all)
    print(f"crime: {year}; {len(muni)} municipal services matched; {filled}/{len(land)} land hexes have an index;"
          f" jurisdictions without a rural figure: {sorted(unmatched)}")

    def domain(vals):
        have = np.array([v for v in vals if v is not None], dtype=float)
        lo, hi = np.percentile(have, [2, 98])
        return [float(f"{lo:.3g}"), float(f"{max(hi, lo + 1e-6):.3g}")]

    tail = (f" Canada 2006 = 100; British Columbia as a whole was {province[0]:g} in {year}." if province else "") + (
        " Each hex takes its municipality's police service where it has one, otherwise the rural figure of the RCMP"
        " detachment that polices it. Rates are per resident, so places with many visitors (resort towns, regional"
        " shopping and service centres) score high. Blank hexes: the index is not published for that service."
        " Colours span the 2nd–98th percentile of hexes; values beyond are drawn at the end colours.")
    ramp = ["#fff4ec", "#f9c6a8", "#ee8a6a", "#d24a3f", "#9c1f2e", "#4a0a1a"]
    new = [
        {"id": "crime", "group": "life", "name": "Crime", "icon": "l-crime", "emoji": "🚨", "unit": "crime severity index",
         "format": "float", "scale": "log", "higher_is": "bad", "ramp": ramp, "source": "crime_csi", "values": vals_all,
         "domain": domain(vals_all),
         "description": f"Police-reported crime in {year}, weighted by seriousness (Statistics Canada's crime severity index)." + tail},
        {"id": "violent_crime", "group": "life", "name": "Violent crime", "icon": "l-violent-crime", "emoji": "⚠️",
         "unit": "violent crime severity index", "format": "float", "scale": "log", "higher_is": "bad",
         "ramp": ["#fbf0f6", "#e7b7d3", "#cc7bb0", "#a5428c", "#6d1a63", "#330a35"], "source": "crime_csi", "values": vals_vio,
         "domain": domain(vals_vio),
         "description": f"Police-reported violent crime in {year}, weighted by seriousness (Statistics Canada's violent crime severity index)." + tail},
    ]
    lens_file = json.loads((OUT / "lenses.json").read_text())
    lens_file["lenses"] = [l for l in lens_file["lenses"] if l["id"] not in {x["id"] for x in new}] + new
    write_json("lenses", lens_file)


if __name__ == "__main__":
    build()
