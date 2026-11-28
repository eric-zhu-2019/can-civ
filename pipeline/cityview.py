"""citizens.json and districts.json in usaciv's data contracts, for the City View.

citizens  the people of each city by occupation, age, commute, education and immigration (2021 Census Profile)
districts industry specialisations as strategy-game districts

Districts differ from usaciv's. usaciv uses detailed U.S. job counts by employer (BLS QCEW, 4-digit industries).
Canada publishes nothing like it for municipalities, so here a district is judged on the census's 20 industry
sectors, counted where workers *live*. That is coarser (no Aerodrome or Encampment, no named specialities) and
a commuter suburb shows what its residents do, not what is located there. The rule text says so.
"""

from __future__ import annotations

import json

import numpy as np

from common import OUT, WORK, World, write_json
from hexgrid import HexGrid
import sources as S

FIGURES = {"workforce": 20, "age": 10, "commute": 10}
ROWS = {"workforce": "Labour force 15+ by occupation", "age": "Residents by age", "commute": "Employed people by how they get to work",
        "education": "Adults 25–64 by education", "nativity": "Residents by immigration"}
# usaciv's category keys (its art is drawn per key) → our labels and census lines
GROUPS = {
    "workforce": [
        ("executive", "Senior managers & legislators", "c-executive", "NOC 0", ["occ_0"]),
        ("engineer", "Scientists, engineers & tech workers", "c-engineer", "NOC 2", ["occ_2"]),
        ("scholar", "Teachers, lawyers, public servants & artists", "c-scholar", "NOC 4 + 5", ["occ_4", "occ_5"]),
        ("healer", "Health workers", "c-healer", "NOC 3", ["occ_3"]),
        ("service", "Sales & service workers", "c-service", "NOC 6", ["occ_6"]),
        ("clerk", "Business, finance & office workers", "c-clerk", "NOC 1", ["occ_1"]),
        ("farmer", "Farmers, fishers, foresters & miners", "c-farmer", "NOC 8", ["occ_8"]),
        ("builder", "Trades, transport & equipment operators", "c-builder", "NOC 7", ["occ_7"]),
        ("maker", "Manufacturing & utilities workers", "c-maker", "NOC 9", ["occ_9"]),
    ],
    "age": [
        ("child", "Children (under 15)", "c-child", "0–14", ["age_0_14"]),
        ("young", "Young adults (15–34)", "c-young", "15–34", ["age_15_19", "age_20_24", "age_25_29", "age_30_34"]),
        ("midlife", "Midlife (35–64)", "c-midlife", "35–64", ["age_35_39", "age_40_44", "age_45_49", "age_50_54", "age_55_59", "age_60_64"]),
        ("elder", "Seniors (65+)", "c-elder", "65+", ["age_65"]),
    ],
    "commute": [
        ("drove_alone", "Drive", "c-drove-alone", "car, truck or van, as driver", ["driver"]),
        ("carpool", "Ride as a passenger", "c-carpool", "car, truck or van, as passenger", ["passenger"]),
        ("transit", "Public transit", "c-transit", "public transit", ["transit"]),
        ("walk", "Walk", "c-walk", "walked", ["walk"]),
        ("other", "Bicycle & other", "c-other", "bicycle + other method", ["bicycle", "other"]),
        ("home", "Work at home", "c-home", "worked at home", ["at_home"]),
    ],
    "education": [
        ("less_than_hs", "No certificate", "c-less-than-hs", "no certificate, diploma or degree", ["edu_none"]),
        ("high_school", "High school", "c-high-school", "high school diploma", ["edu_hs"]),
        ("some_college", "College, trades or below bachelor", "c-some-college", "postsecondary below bachelor level", ["edu_below_bach"]),
        ("bachelors", "Bachelor's degree", "c-bachelors", "bachelor's degree", ["edu_bach"]),
        ("graduate", "Above bachelor's", "c-graduate", "bachelor's or higher − bachelor's", ["edu_bach_plus", "-edu_bach"]),
    ],
    "nativity": [
        ("born_in_state", "Born in Canada", "c-born-in-state", "non-immigrants", ["non_imm"]),
        ("other_state", "Immigrated before 2001", "c-other-state", "immigrants, before 2001", ["imm_pre1980", "imm_1980_90", "imm_1991_2000"]),
        ("native_abroad", "Non-permanent residents", "c-native-abroad", "non-permanent residents", ["npr"]),
        ("foreign_born", "Immigrated 2001–2021", "c-foreign-born", "immigrants, 2001–2021", ["imm_2001_10", "imm_2011_21"]),
    ],
}
RULE = {"specialist_high": 1.5, "specialist_low": 0.67, "min_share": 0.01, "max_high": 4, "max_low": 2,
        "text": "Figures are rounded with the largest-remainder method so each row adds up exactly. A specialist is a category whose share is at least 1.5× or at most 0.67× British Columbia's share (categories under 1% both in the city and in BC are skipped)."}


def largest_remainder(shares: dict, n: int) -> dict:
    raw = {k: v * n for k, v in shares.items()}
    out = {k: int(np.floor(v)) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - out[k], reverse=True)[: n - sum(out.values())]:
        out[k] += 1
    return out


def person_row(r, national=None, reliable=True):
    def val(k):
        v = r.get(k[1:] if k.startswith("-") else k)
        if v is None or v != v:
            return None
        return -float(v) if k.startswith("-") else float(v)

    row = {}
    for name, cats in GROUPS.items():
        counts = {}
        for key, _, _, _, lines in cats:
            vals = [val(k) for k in lines]
            counts[key] = None if any(v is None for v in vals) else max(0, int(round(sum(vals))))
        if any(v is None for v in counts.values()) or sum(counts.values()) <= 0:
            row[name] = None
            continue
        total = sum(counts.values())
        shares = {k: round(v / total, 3) for k, v in counts.items()}
        entry = {"total": total, "counts": counts, "shares": shares}
        if name in FIGURES:
            entry["figures"] = largest_remainder({k: v / total for k, v in counts.items()}, FIGURES[name])
        if name == "age":
            entry["median"] = r.get("median_age") if r.get("median_age") == r.get("median_age") else None
        if name == "education":
            entry["bachelors_plus"] = round((counts["bachelors"] + counts["graduate"]) / total, 3)
        if name == "nativity":
            entry["foreign_born"] = round((counts["other_state"] + counts["foreign_born"]) / total, 3)
            entry["born_in_state"] = shares["born_in_state"]
        row[name] = entry
    if national is None:
        row["specialists"] = []
        return row
    spec = []
    for name in GROUPS:
        if not row[name] or not national[name]:
            continue
        for key, share in ((k, v / row[name]["total"]) for k, v in row[name]["counts"].items()):
            nat = national[name]["counts"][key] / national[name]["total"]
            if (share < RULE["min_share"] and nat < RULE["min_share"]) or nat <= 0:
                continue
            ratio = share / nat
            if ratio >= RULE["specialist_high"] or ratio <= RULE["specialist_low"]:
                spec.append({"row": name, "key": key, "share": round(share, 3), "national": round(nat, 3), "ratio": round(ratio, 2)})
    high = sorted((s for s in spec if s["ratio"] >= 1), key=lambda s: -s["ratio"])[: RULE["max_high"]]
    low = sorted((s for s in spec if s["ratio"] < 1), key=lambda s: s["ratio"])[: RULE["max_low"]]
    row["specialists"] = high + low
    row["reliable"] = reliable
    return row


def citizens(cities):
    p = S.sdmx("people_csd", S.PEOPLE)
    bc = S.sdmx("people_pr", S.PEOPLE).loc["59"].to_dict()
    national = person_row(bc)
    out = {}
    for c in cities:
        # small places: the 25% sample makes their figures less certain
        out[c["id"]] = person_row(p.loc[c["id"]].to_dict(), national, reliable=c["population"] >= 15000) if c["id"] in p.index else None
    groups = {name: [{"key": k, "label": label, "icon": icon, "lines": lines} for k, label, icon, lines, _ in cats] for name, cats in GROUPS.items()}
    write_json("citizens", {"version": 1, "vintage": "2021 Census", "year": 2021, "sources": ["census_profile"], "figures": FIGURES, "rows": ROWS,
                            "groups": groups, "rule": RULE, "national": national, "cities": out})
    print(f"cityview: citizens for {sum(1 for v in out.values() if v)} of {len(cities)} cities")


# usaciv district ids → census industry sectors (our job keys). Aerodrome and Encampment have no sector of their own.
CATALOG = [
    ("campus", "Campus", "d-campus", "#4a7bd0", ("scientific", "Knowledge city"), ["professional", "education", "information"],
     "Science, technology and learning: professional, scientific & technical services, education, and information & culture."),
    ("commercial_hub", "Commercial hub", "d-commercial-hub", "#d0a23a", ("commercial", "Finance city"), ["finance"],
     "Finance and insurance."),
    ("industrial_zone", "Industrial zone", "d-industrial-zone", "#c2643a", ("industrial", "Factory town"), ["manufacturing", "mining"],
     "Manufacturing, and mining, quarrying, oil and gas."),
    ("harbor", "Harbor", "d-harbor", "#2f8fb0", ("maritime", "Port city"), ["transportation"],
     "Transportation and warehousing, in a city on the water. The census sector also covers trucking, rail and air, so this is a looser test than a true port count."),
    ("theater_square", "Theater square", "d-theater-square", "#a15bc4", ("cultural", "Arts city"), ["arts"],
     "Arts, entertainment and recreation."),
    ("entertainment_complex", "Entertainment complex", "d-entertainment-complex", "#d0508a", ("entertainment", "Resort city"), ["accommodation"],
     "Accommodation and food services: hotels, resorts, restaurants."),
    ("government_plaza", "Government plaza", "d-government-plaza", "#8a9a5b", ("governmental", "Government town"), ["public_admin"],
     "Public administration: federal, provincial, local and Indigenous government."),
    ("aqueduct", "Aqueduct & dam", "d-aqueduct", "#3aa0a0", ("utility", "Utility town"), ["utilities"],
     "Utilities: electric power, water, sewage and gas."),
]
DRULE = {"min_lq": 1.25, "min_jobs": 1000, "min_share": 0.01, "specialty_lq": 3.0, "specialty_jobs": 5000, "specialty_share": 0.005, "max_per_city": 5,
         "harbor_needs_water": True, "badge_lq": 6.0, "badge_share": 0.03, "college_share": 0.15,
         "text": "A district appears when the city's residents work in its industries at 1.25 times British Columbia's share or more, and they number at least 1,000 or 1% of the city's labour force. Up to five, ranked by how many workers that is above BC's norm. A Harbor also needs a hex on or next to water. These are the census's 20 industry sectors counted where workers live, not jobs counted at employers, so a commuter suburb shows what its residents do.",
         "county_note": ""}


def districts(cities, nation, grid: HexGrid, w):
    water = w["water"]
    near_water = (water != 0) | grid.any_neighbour(water != 0)
    nat_jobs = nation["nation"]["jobs"]
    nat_total = sum(v or 0 for v in nat_jobs.values())
    out = {}
    for c in cities:
        jobs = c["jobs"]
        total = sum(v or 0 for v in jobs.values())
        if total <= 0:
            out[c["id"]] = None
            continue
        ds = []
        for did, _, _, _, _, sectors, _ in CATALOG:
            emp = sum(jobs.get(s) or 0 for s in sectors)
            nat = sum(nat_jobs.get(s) or 0 for s in sectors) / nat_total
            share = emp / total
            lq = share / nat if nat else 0
            if lq < DRULE["min_lq"] or not (emp >= DRULE["min_jobs"] or share >= DRULE["min_share"]):
                continue
            if did == "harbor" and not any(near_water[cell] for cell in c["footprint"]):
                continue
            ds.append({"id": did, "lq": round(lq, 2), "emp": int(emp), "share": round(share, 3), "avg_pay": None, "sub": None, "sub_lq": None,
                       "sub_emp": None, "sub_lower_bound": False, "via": "broad", "strength": int(round(emp - emp / lq)), "suppressed": 0, "lower_bound": False})
        ds.sort(key=lambda d: -d["strength"])
        ds = ds[: DRULE["max_per_city"]]
        badge = None
        if ds:
            strong = next((d for d in ds if d["lq"] >= DRULE["badge_lq"] and d["share"] >= DRULE["badge_share"]), ds[0])
            cat = next(x for x in CATALOG if x[0] == strong["id"])
            label = "Capital city" if strong["id"] == "government_plaza" and c.get("capital") else cat[4][1]
            badge = {"id": cat[4][0], "label": label, "district": strong["id"], "basis": "census",
                     "text": f"{cat[1]}: {strong['lq']:.1f}× British Columbia's share of workers"}
        out[c["id"]] = {"emp": int(total), "avg_pay": None, "counties": [1, 1], "top": [], "districts": ds, "badge": badge}
    catalog = [{"id": did, "name": name, "icon": icon, "color": color, "naics": sectors, "own": [], "sub": {},
                "badge": {"id": badge[0], "label": badge[1], "labels": {}}, "description": desc, "caveat": None}
               for did, name, icon, color, badge, sectors, desc in CATALOG]
    write_json("districts", {"version": 1, "vintage": "2021 Census, labour force by industry sector", "year": 2021, "sources": ["census_profile"],
                             "rule": DRULE, "catalog": catalog, "industries": {}, "national": {"emp": int(nat_total), "avg_pay": None},
                             "cities": out, "counties": {}})
    n = sum(1 for v in out.values() if v and v["districts"])
    badges = {}
    for v in out.values():
        if v and v["badge"]:
            badges[v["badge"]["label"]] = badges.get(v["badge"]["label"], 0) + 1
    print(f"cityview: districts for {n} cities; badges {badges}")


def build():
    world = World.load()
    grid = HexGrid(world.width, world.height)
    w = np.load(WORK / "world.npz")
    cities = json.loads((OUT / "cities.json").read_text())
    nation = json.loads((OUT / "nation.json").read_text())
    citizens(cities)
    districts(cities, nation, grid, w)


if __name__ == "__main__":
    build()
