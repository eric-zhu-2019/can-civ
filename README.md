# BC Civ

British Columbia drawn like a 4X strategy map: painted hex terrain, cities with yields, lenses and resources, all
from Canadian public data.

The frontend in `web/` is **[usaciv](https://karpathy.ai/usaciv) by Andrej Karpathy** (MIT), fed with BC data in
usaciv's data contracts. See `NOTICE.md` and `third_party/usaciv-LICENSE`.

## Demo

[British Columbia](https://j3ai.dev/canciv/) and [all of Canada](https://j3ai.dev/canciv/?map=canada). The button
at the right of the top bar switches between them.

| British Columbia | Canada |
|---|---|
| [![The BC map: regional districts, resources and terrain](docs/img/bc.jpg)](https://j3ai.dev/canciv/) | [![The Canada map: provinces, territories and metro areas](docs/img/canada.jpg)](https://j3ai.dev/canciv/?map=canada) |

## How BC maps onto usaciv

| usaciv | here |
|---|---|
| nation | British Columbia |
| states | the 29 regional districts (census divisions) |
| counties | the 751 census subdivisions (municipalities, electoral areas, reserves) |
| cities | incorporated municipalities of 5,000+ people (2021 Census), one hex each |

The hex grid is usaciv's (pointy-top, odd-r), with hexes of 8 km radius: 16,129 cells, about 5,700 of them BC land.
The frontend's art is tuned for a radius of 25 map units, so coordinates are written in map units of 0.32 km
(`units_per_km` in `world.json`).

## National map (prototype)

`?map=canada` (https://j3ai.dev/canciv/?map=canada) shows all of Canada from `web/data/canada/`: 25 km hexes (one map
unit is one km), the 13 provinces and territories as states, the 293 census divisions as counties and the 152 CMAs
and CAs as cities, with census-division lenses. The **Canada** / **BC** button in the top bar switches maps, and BC's
panel on the national map links to the detailed BC map. The advisors, City View and the outage layer use BC-only data
and are left out there (`web/js/app/place.js`).

```bash
cd pipeline && uv run python canada.py
```

`canada.py` downloads its extra inputs into `raw/canada/` (census division and CMA boundaries from NRCan's mirror of
Statistics Canada's 2016 files, whose division codes match 2021; ETOPO 2022 at 60″) and reuses the Census Profile and
GDP tables that `download.py` fetches, which cover all of Canada.

## Layout

- `web/` — the static site (plain ES modules and Canvas 2D; no build step). Data in `web/data/*.json`.
- `pipeline/` — Python: `download.py` fetches the sources into `raw/`; `build.py` runs
  `world.py` (terrain), `people.py` (cities, districts, province) and `extras.py` (lenses, resources, sources).
- `docs/USACIV_DATA_CONTRACTS.md` — usaciv's data contracts, the spec the pipeline writes to.

## Build and run

```bash
cd pipeline && uv sync && .venv/bin/python download.py && .venv/bin/python build.py
```

```bash
python3 -m http.server 5173 --directory web
```

## Deploy

The site is static files. It is hosted on Cloudflare (Workers static assets, `wrangler.jsonc`). A small Worker
(`worker/index.js`) serves it under `/canciv/`: it redirects `/canciv` to `/canciv/` and strips the prefix; the j3ai.dev root redirects to `/canciv/`, and
www.j3ai.dev to j3ai.dev. The app
uses relative URLs only, so it runs under any path that ends in a slash.

```bash
wrangler deploy
```

Live at https://j3ai.dev/canciv/ (route `j3ai.dev/canciv*` in `wrangler.jsonc`; the zone has proxied placeholder
records `A @` and `A www`, both `192.0.2.1`, so requests reach Cloudflare).

## Data sources

Statistics Canada 2021 Census Profile (SDMX API) and GDP by metro (36-10-0468); 2021 census boundaries and the
1:125,000 coastline from the BC Data Catalogue; NOAA ETOPO 2022; NRCan 2020 Land Cover of Canada; BC Freshwater
Atlas lakes; Natural Earth; NRCan/NACEI power plants; BC MINFILE; BC timber mills; BC Energy Regulator wells;
Statistics Canada crime severity index by police service (35-10-0063) with the BC police jurisdiction boundaries (used
only to assign rural hexes to their RCMP detachment). Each is listed in the in-app Almanac.

The **Power outages** map layer is live: the page asks the Worker for `api/outages`, and the Worker fetches BC Hydro's
outage map feed (which sends no CORS headers), keeps the fields the map uses and lets Cloudflare cache it for two
minutes. Run the site with the Worker locally with `npx wrangler dev` (http://localhost:8787); a plain static server
serves everything but the outage layer.

## Not yet adapted from usaciv

All advisors are adapted. Military uses Department of National Defence land mapped in OpenStreetMap (no official
open inventory or per-base headcount) and the 2021 Census counts of serving members and Veterans by CMA/CA; there is
no provincial defence-spending table. Trade routes come from the Canadian Freight Analysis Framework (2017), which
splits BC into only the Vancouver CMA and the rest of the province and leaves out marine and pipeline freight. There is
no yearly population series for cities, and no port tonnage.
