# Canada Civ

Canada drawn like a 4X strategy map: painted hex terrain, cities with yields, lenses and resources, all from Canadian
public data. There are two maps: a detailed one of British Columbia and one of the whole country.

The frontend in `web/` is **[usaciv](https://karpathy.ai/usaciv) by Andrej Karpathy** (MIT), fed with Canadian data in
usaciv's data contracts. See `NOTICE.md` and `third_party/usaciv-LICENSE`.

## Demo

Live at **[j3ai.dev/canciv](https://j3ai.dev/canciv/)** (all of Canada), with British Columbia in detail at
**[j3ai.dev/canciv/?map=bc](https://j3ai.dev/canciv/?map=bc)**. The **BC** / **Canada** button at the right of the top
bar switches between them, and BC's panel on the Canada map opens the BC map.

![A tour of the BC map: terrain, City View, lenses, trade routes, advisors and search](docs/img/demo.gif)

| Canada | British Columbia |
|---|---|
| [![The Canada map: provinces, territories and metro areas](docs/img/canada.jpg)](https://j3ai.dev/canciv/) | [![The BC map: regional districts, resources and terrain](docs/img/bc.jpg)](https://j3ai.dev/canciv/?map=bc) |

## Two maps

The same frontend draws two maps. `web/js/app/place.js` picks one from the `map` query parameter and sets its data
folder and wording.

| usaciv | BC map (`./?map=bc`) | Canada map (`./`, the default) |
|---|---|---|
| nation | British Columbia | Canada |
| states | the 29 regional districts (census divisions) | the 13 provinces and territories |
| counties | the 751 census subdivisions (municipalities, electoral areas, reserves) | the 293 census divisions |
| cities | incorporated municipalities of 5,000+ people (2021 Census), one hex each | the 152 census metropolitan areas and agglomerations (CMAs and CAs) |
| hexes | 8 km radius, 16,129 cells, about 5,700 of them BC land | 25 km radius, 17,292 cells, about 5,800 of them Canadian land |
| projection | BC Albers (EPSG:3005) | Canada Atlas Lambert (EPSG:3978) |
| data | `web/data/` | `web/data/canada/` |

Both use usaciv's hex grid (pointy-top, odd-r). The frontend's art is tuned for a radius of 25 map units, so the BC
map writes coordinates in map units of 0.32 km and the Canada map in units of 1 km (`units_per_km` in `world.json`).

### What the Canada map has

Terrain, borders, rivers, province and territory panels, city panels with yields and jobs, search, and ten lenses
(population density, income, home value, median age, immigrants, Indigenous identity, degrees, home ownership, forest
and farmland). It is coarser than the BC map:

- Lenses other than forest and farmland use census-division figures, so population density is averaged over each
  division; there is no national per-hex density.
- GDP is from 36-10-0468 for CMAs; for CAs it is the province's non-CMA GDP shared out by labour force, and flagged as
  an estimate.
- The advisors, City View, resources and the power outage layer use BC-only data and are left out.
- BC's panel on the national map links to the detailed BC map. Old BC links without `?map=bc` (those naming a BC
  municipality or regional district) still open the BC map, and `?map=canada` redirects to the default page.

## Layout

- `web/` — the static site (plain ES modules and Canvas 2D; no build step). BC data in `web/data/*.json`, Canada data
  in `web/data/canada/*.json`.
- `pipeline/` — Python: `download.py` fetches the sources into `raw/`; `build.py` runs
  `world.py` (terrain), `people.py` (cities, districts, province) and `extras.py` (lenses, resources, sources) for the
  BC map; `canada.py` builds the Canada map.
- `docs/USACIV_DATA_CONTRACTS.md` — usaciv's data contracts, the spec the pipeline writes to.

## Build and run

```bash
cd pipeline && uv sync && .venv/bin/python download.py && .venv/bin/python build.py
```

Then the Canada map (it reuses the national Census Profile and GDP tables that `download.py` fetches, and downloads its
own extra inputs into `raw/canada/`):

```bash
cd pipeline && .venv/bin/python canada.py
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

The Canada map adds Statistics Canada's census division and CMA/CA boundaries (the 2016 files from NRCan's mirror,
whose division codes match 2021; the 2021 boundary service was not reachable), CMA and CA names from 17-10-0148, NOAA
ETOPO 2022 at 60″, and Natural Earth populated places for city centres.

The **Power outages** map layer is live: the page asks the Worker for `api/outages`, and the Worker fetches BC Hydro's
outage map feed (which sends no CORS headers), keeps the fields the map uses and lets Cloudflare cache it for two
minutes. Run the site with the Worker locally with `npx wrangler dev` (http://localhost:8787); a plain static server
serves everything but the outage layer.

## Not yet adapted from usaciv

On the BC map, all advisors are adapted. Military uses Department of National Defence land mapped in OpenStreetMap (no official
open inventory or per-base headcount) and the 2021 Census counts of serving members and Veterans by CMA/CA; there is
no provincial defence-spending table. Trade routes come from the Canadian Freight Analysis Framework (2017), which
splits BC into only the Vancouver CMA and the rest of the province and leaves out marine and pipeline freight. There is
no yearly population series for cities, and no port tonnage. The Canada map has none of the advisors yet.

## License

MIT (`LICENSE`). The frontend is derived from usaciv, also MIT; its licence is in `third_party/usaciv-LICENSE` and
`NOTICE.md` says what was changed. The data in `web/data/` comes from the public sources above and stays under their
own terms (mostly the Open Government Licence – Canada, the Statistics Canada Open Licence and the Open Government
Licence – British Columbia; the defence sites are OpenStreetMap data under the ODbL; Natural Earth and NOAA ETOPO
are public domain).
