"""Every input dataset: where it comes from, its licence, and where download.py puts it under raw/.

www12.statcan.gc.ca blocks scripted downloads (Cloudflare challenge), so census geography comes from the BC
Data Catalogue WFS (StatCan 2021 boundaries republished by BC Stats) and profile data from StatCan's SDMX API.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from common import RAW

WFS = "https://openmaps.gov.bc.ca/geo/pub/wfs?service=WFS&version=2.0.0&request=GetFeature&outputFormat=json&typeName=pub:"
SDMX = "https://api.statcan.gc.ca/census-recensement/profile/sdmx/rest/data/STC_CP,"
NE = "https://naciscdn.org/naturalearth/10m/"
ETOPO15 = "https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO2022/data/15s/15s_surface_elev_gtif/ETOPO_2022_v1_15s_{t}_surface.tif"
NACEI = "https://geoappext.nrcan.gc.ca/arcgis/rest/services/NACEI/energy_infrastructure_of_north_america_en/MapServer/{layer}/query?where=StateProv%3D%27British%20Columbia%27&outFields=*&outSR=4326&f=geojson"

# Census Profile characteristics (SDMX codes — these differ from the comprehensive-CSV CHARACTERISTIC_IDs).
CHAR = {
    "pop2021": 1, "pop2016": 2, "land_km2": 7, "median_age": 40, "median_hh_income": 229,
    "indig_total": 1388, "indig": 1389, "tenure_total": 1400, "owner": 1401, "renter": 1402,
    "dwelling_median": 1474, "dwelling_avg": 1475, "rent_median": 1480,
    "imm_total": 1513, "imm": 1515, "edu2564_total": 2014, "edu2564_bach": 2024,
    "lf_total": 2223, "lf": 2224, "unemployed": 2226, "unemp_rate": 2230,
    "ind_all": 2261,
}
NAICS = [("agriculture", "11", "Agriculture, forestry, fishing & hunting"), ("mining", "21", "Mining, quarrying, oil & gas"),
         ("utilities", "22", "Utilities"), ("construction", "23", "Construction"), ("manufacturing", "31-33", "Manufacturing"),
         ("wholesale", "41", "Wholesale trade"), ("retail", "44-45", "Retail trade"), ("transportation", "48-49", "Transportation & warehousing"),
         ("information", "51", "Information & culture"), ("finance", "52", "Finance & insurance"), ("real_estate", "53", "Real estate"),
         ("professional", "54", "Professional, scientific & technical"), ("management", "55", "Management of companies"),
         ("admin", "56", "Administrative & support, waste mgmt"), ("education", "61", "Educational services"),
         ("health", "62", "Health care & social assistance"), ("arts", "71", "Arts, entertainment & recreation"),
         ("accommodation", "72", "Accommodation & food services"), ("other", "81", "Other services"), ("public_admin", "91", "Public administration")]
for k, (key, _, _) in enumerate(NAICS):
    CHAR["ind_" + key] = 2262 + k
CHAR_LIST = "+".join(str(v) for v in sorted(set(CHAR.values())))

# Census Profile characteristics behind the City View's citizens (SDMX codes).
PEOPLE = {
    "age_0_14": 9, "age_15_19": 14, "age_20_24": 15, "age_25_29": 16, "age_30_34": 17, "age_35_39": 18, "age_40_44": 19,
    "age_45_49": 20, "age_50_54": 21, "age_55_59": 22, "age_60_64": 23, "age_65": 24, "median_age": 40,
    "occ_all": 2248, "occ_0": 2249, "occ_1": 2250, "occ_2": 2251, "occ_3": 2252, "occ_4": 2253, "occ_5": 2254, "occ_6": 2255,
    "occ_7": 2256, "occ_8": 2257, "occ_9": 2258,
    "commute_total": 2603, "driver": 2605, "passenger": 2606, "transit": 2607, "walk": 2608, "bicycle": 2609, "other": 2610, "at_home": 2594,
    "edu_total": 2014, "edu_none": 2015, "edu_hs": 2016, "edu_below_bach": 2018, "edu_bach_plus": 2024, "edu_bach": 2025,
    "imm_total": 1513, "non_imm": 1514, "imm": 1515, "imm_pre1980": 1516, "imm_1980_90": 1517, "imm_1991_2000": 1518,
    "imm_2001_10": 1519, "imm_2011_21": 1520, "npr": 1523,
}
PEOPLE_LIST = "+".join(str(v) for v in sorted(set(PEOPLE.values())))

# Census Profile characteristics behind the census-subdivision table and its lenses (SDMX codes).
EXTRA = {
    "lim_at": 331,
    "commute_dur_total": 2611, "dur_lt15": 2612, "dur_15_29": 2613, "dur_30_44": 2614, "dur_45_59": 2615, "dur_60": 2616,
    "rel_total": 1935, "buddhist": 1936, "christian": 1937, "catholic": 1942, "orthodox": 1943, "lds": 1945, "jw": 1944,
    "hindu": 1953, "jewish": 1954, "muslim": 1955, "sikh": 1956, "indigenous_spirit": 1957, "other_rel": 1958, "no_religion": 1959,
}
EXTRA_LIST = "+".join(str(v) for v in sorted(set(EXTRA.values())))

GHSL = ("https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_H_GLOBE_R2023A/GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_54009_100/"
        "V1-0/tiles/GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_54009_100_V1_0_{t}.zip")
GHSL_TILES = ["R3_C8", "R3_C9", "R3_C10", "R3_C11", "R4_C8", "R4_C9", "R4_C10"]

# key → (url or list of urls, file under raw/, kind)
FILES: dict[str, dict] = {
    # BC Data Catalogue WFS, EPSG:3005
    "census_divisions": {"url": WFS + "WHSE_HUMAN_CULTURAL_ECONOMIC.CEN_CENSUS_DIVISIONS_SVW", "file": "wfs/census_divisions.geojson"},
    "census_subdivisions": {"url": WFS + "WHSE_HUMAN_CULTURAL_ECONOMIC.CEN_CENSUS_SUBDIVSIONS_SVW", "file": "wfs/census_subdivisions.geojson"},
    "cma": {"url": WFS + "WHSE_HUMAN_CULTURAL_ECONOMIC.CEN_CENSUS_METRO_AREAS_SVW", "file": "wfs/cma.geojson"},
    "dissemination_blocks": {"url": WFS + "WHSE_HUMAN_CULTURAL_ECONOMIC.CEN_CENSUS_DISSEM_BLOCKS_SVW&propertyName=DISSEMINATION_BLOCK_ID,DISSEMINATION_AREA_ID,REP_PNT_LATITUDE,REP_PNT_LONGITUDE",
                             "file": "wfs/dissemination_blocks.geojson", "pages": 6},
    "bc_coast": {"url": WFS + "WHSE_BASEMAPPING.NTS_BC_COASTLINE_POLYS_125M", "file": "wfs/bc_coast.geojson", "pages": 1},
    "bc_province": {"url": WFS + "WHSE_LEGAL_ADMIN_BOUNDARIES.ABMS_PROVINCE_SP", "file": "wfs/bc_province.geojson"},
    "mines": {"url": WFS + "WHSE_MINERAL_TENURE.MINFIL_MINERAL_FILE&CQL_FILTER=STATUS_CODE%3D%27PROD%27", "file": "wfs/mines.geojson"},
    "mills": {"url": WFS + "WHSE_IMAGERY_AND_BASE_MAPS.GSR_TMBR_PRCSSING_FAC_SV", "file": "wfs/mills.geojson"},
    "wells": {"url": WFS + "WHSE_MINERAL_TENURE.OG_SURFACE_HOLE_STATUS_SP&propertyName=WELL_AUTHORITY_NUMBER,BORE_FLUID_TYPE,WELL_ACTIVITY,OPERATION_TYPE,GEOMETRY",
              "file": "wfs/wells.geojson", "pages": 4},
    # BC Digital Road Atlas: freeways, highways and ferry routes, with bridges / tunnels / snowsheds as feature types
    # (fetched in parts by filter: paging deep into this very large layer times out)
    "dra_roads": {"url": WFS + "WHSE_BASEMAPPING.DRA_DGTL_ROAD_ATLAS_MPAR_SP&propertyName=FEATURE_TYPE,ROAD_CLASS,HIGHWAY_ROUTE_NUMBER,ROAD_NAME_FULL,ROAD_NAME_ALIAS1,ROAD_SURFACE,NUMBER_OF_LANES,GEOMETRY",
                  "file": "wfs/dra_roads.geojson",
                  "parts": ["ROAD_CLASS='freeway'", "ROAD_CLASS='ferry'", "ROAD_CLASS='highway' AND HIGHWAY_ROUTE_NUMBER IS NULL"]
                  + [f"ROAD_CLASS='highway' AND HIGHWAY_ROUTE_NUMBER >= '{lo}' AND HIGHWAY_ROUTE_NUMBER < '{hi}'"
                     for lo, hi in [("0", "16"), ("16", "2"), ("2", "3"), ("3", "5"), ("5", "9"), ("9", "97"), ("97", "98"), ("98", "A")]]},
    # BC Freshwater Atlas: real lake and river-channel polygons (1:20,000)
    "fwa_lakes": {"url": WFS + "WHSE_BASEMAPPING.FWA_LAKES_POLY&propertyName=GNIS_NAME_1,AREA_HA,GEOMETRY", "file": "wfs/fwa_lakes.geojson",
                  "parts": ["AREA_HA >= 100"]},
    "fwa_rivers": {"url": WFS + "WHSE_BASEMAPPING.FWA_RIVERS_POLY&propertyName=GNIS_NAME_1,AREA_HA,GEOMETRY", "file": "wfs/fwa_rivers.geojson",
                   "parts": ["AREA_HA >= 10"]},
    "national_parks": {"url": WFS + "WHSE_ADMIN_BOUNDARIES.CLAB_NATIONAL_PARKS", "file": "wfs/national_parks.geojson"},
    "provincial_parks": {"url": WFS + "WHSE_TANTALIS.TA_PARK_ECORES_PA_SVW&propertyName=PROTECTED_LANDS_NAME,PROTECTED_LANDS_DESIGNATION,ESTABLISHMENT_DATE,OFFICIAL_AREA_HA,SHAPE",
                         "file": "wfs/provincial_parks.geojson"},
    "parks_attendance": {"url": "https://open.canada.ca/data/dataset/59fb63af-67ae-4495-9c05-d121360aaeb4/resource/35f76db5-3080-4b99-a343-884c221c9487/download/parks-canada-attendance-2024_25.csv",
                         "file": "parks/attendance-2024_25.csv"},
    "gas_fields": {"url": WFS + "WHSE_MINERAL_TENURE.OG_OIL_AND_GAS_FIELDS_SP", "file": "wfs/gas_fields.geojson"},
    # StatCan Census Profile 2021, SDMX CSV
    "profile_csd": {"url": SDMX + f"DF_CSD/A5..1.{CHAR_LIST}.1", "file": "statcan/profile_csd.csv", "sdmx": True},
    "profile_cd": {"url": SDMX + f"DF_CD/A5..1.{CHAR_LIST}.1", "file": "statcan/profile_cd.csv", "sdmx": True},
    "profile_cma": {"url": SDMX + f"DF_CMACA/A5..1.{CHAR_LIST}.1", "file": "statcan/profile_cma.csv", "sdmx": True},
    "profile_pr": {"url": SDMX + f"DF_PR/A5..1.{CHAR_LIST}.1", "file": "statcan/profile_pr.csv", "sdmx": True},
    # the City View's citizens: occupation, age, commuting, education and immigration
    "people_csd": {"url": SDMX + f"DF_CSD/A5..1.{PEOPLE_LIST}.1", "file": "statcan/people_csd.csv", "sdmx": True},
    "people_pr": {"url": SDMX + f"DF_PR/A5..1.{PEOPLE_LIST}.1", "file": "statcan/people_pr.csv", "sdmx": True},
    "extra_csd": {"url": SDMX + f"DF_CSD/A5..1.{EXTRA_LIST}.1", "file": "statcan/extra_csd.csv", "sdmx": True},
    "extra_cd": {"url": SDMX + f"DF_CD/A5..1.{EXTRA_LIST}.1", "file": "statcan/extra_cd.csv", "sdmx": True},
    "extra_pr": {"url": SDMX + f"DF_PR/A5..1.{EXTRA_LIST}.1", "file": "statcan/extra_pr.csv", "sdmx": True},
    "profile_da": {"url": SDMX + "DF_DA/A5..1.1.1", "file": "statcan/profile_da.csv", "sdmx": True},
    # StatCan tables
    "gdp_cma": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/36100468-eng.zip", "file": "statcan/36100468-eng.zip"},
    "pop_cma": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/17100148-eng.zip", "file": "statcan/17100148-eng.zip"},
    "gdp_prov": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/36100402-eng.zip", "file": "statcan/36100402-eng.zip"},
    # Natural Earth 1:10m
    "ne_admin1": {"url": NE + "cultural/ne_10m_admin_1_states_provinces.zip", "file": "ne/ne_10m_admin_1_states_provinces.zip"},
    "ne_lakes": {"url": NE + "physical/ne_10m_lakes.zip", "file": "ne/ne_10m_lakes.zip"},
    "ne_lakes_na": {"url": NE + "physical/ne_10m_lakes_north_america.zip", "file": "ne/ne_10m_lakes_north_america.zip"},
    "ne_rivers": {"url": NE + "physical/ne_10m_rivers_lake_centerlines.zip", "file": "ne/ne_10m_rivers_lake_centerlines.zip"},
    "ne_rivers_na": {"url": NE + "physical/ne_10m_rivers_north_america.zip", "file": "ne/ne_10m_rivers_north_america.zip"},
    "ne_land": {"url": NE + "physical/ne_10m_land.zip", "file": "ne/ne_10m_land.zip"},
    "ne_rail": {"url": NE + "cultural/ne_10m_railroads.zip", "file": "ne/ne_10m_railroads.zip"},
    "ne_rail_na": {"url": NE + "cultural/ne_10m_railroads_north_america.zip", "file": "ne/ne_10m_railroads_north_america.zip"},
    "ne_ports": {"url": NE + "cultural/ne_10m_ports.zip", "file": "ne/ne_10m_ports.zip"},
    # OurAirports (public domain): every airport with its codes, type and position
    "airports": {"url": "https://davidmegginson.github.io/ourairports-data/airports.csv", "file": "airports/airports.csv"},
    # StatCan 23-10-0253: passengers enplaned and deplaned at Canadian airports
    "air_passengers": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/23100253-eng.zip", "file": "statcan/23100253-eng.zip"},
    "ne_roads_na": {"url": NE + "cultural/ne_10m_roads_north_america.zip", "file": "ne/ne_10m_roads_north_america.zip"},
    # NOAA ETOPO 2022, 15 arc-second tiles (named by upper-left corner)
    **{f"etopo_{t}": {"url": ETOPO15.format(t=t), "file": f"etopo/{t}.tif"} for t in
       ["N60W150", "N60W135", "N60W120", "N75W150", "N75W135", "N75W120"]},
    # EU JRC Global Human Settlement Layer: average net building height, 2018, 100 m (Mollweide tiles over BC)
    **{f"ghsl_{t}": {"url": GHSL.format(t=t), "file": f"ghsl/{t}.zip"} for t in GHSL_TILES},
    # NRCan power plants (NACEI 2017)
    "plants_renew": {"url": NACEI.format(layer=28), "file": "nacei/renew_ge1mw.geojson"},
    "plants_all": {"url": NACEI.format(layer=15), "file": "nacei/all_ge100mw.geojson"},
}

# Defence: OpenStreetMap military land in BC (Overpass, with geometry) and the 2021 Census military-experience tables
OSM_MILITARY = ('[out:json][timeout:240];area["ISO3166-2"="CA-BC"][admin_level=4]->.bc;'
                '(way["landuse"="military"](area.bc);relation["landuse"="military"](area.bc);'
                'way["military"~"^(base|naval_base|airfield|range|training_area|danger_area)$"](area.bc);'
                'relation["military"~"^(base|naval_base|airfield|range|training_area|danger_area)$"](area.bc););out geom;')
FILES.update({
    "osm_military": {"overpass": OSM_MILITARY, "url": "https://overpass-api.de/api/interpreter", "file": "defence/osm_military.json"},
    "caf_serving": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/98100141-eng.zip", "file": "defence/98100141-eng.zip"},
    "cfaf": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/23100142-eng.zip", "file": "trade/23100142-eng.zip"},
    "caf_veterans": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/98100142-eng.zip", "file": "defence/98100142-eng.zip"},
    "crime_csi": {"url": "https://www150.statcan.gc.ca/n1/tbl/csv/35100063-eng.zip", "file": "crime/35100063-eng.zip"},
    "police_jurisdictions": {"url": WFS + "WHSE_ADMIN_BOUNDARIES.ADM_POLICE_JRSDCTN_BNDRY_SP", "file": "wfs/police_jurisdictions.geojson"},
})

# Read remotely (cloud-optimised GeoTIFF, only the BC window at a reduced level is fetched).
LANDCOVER_URL = "https://datacube-prod-data-public.s3.ca-central-1.amazonaws.com/store/land/landcover/landcover-2020-classification.tif"

SOURCES = [
    {"id": "census_profile", "title": "Census Profile, 2021 Census of Population (98-401)", "publisher": "Statistics Canada",
     "url": "https://www12.statcan.gc.ca/census-recensement/2021/dp-pd/prof/index.cfm", "license": "Statistics Canada Open Licence",
     "description": "Population and 2016→2021 growth, labour force by industry (NAICS 2017), household income, dwelling values, rent, education, immigration, Indigenous identity, tenure and unemployment for BC, its census divisions, subdivisions, dissemination areas and CMAs/CAs, via the Census Profile SDMX API."},
    {"id": "census_boundaries", "title": "2021 Census boundaries (CD, CSD, CMA/CA, dissemination blocks)", "publisher": "Statistics Canada, via BC Data Catalogue",
     "url": "https://catalogue.data.gov.bc.ca/", "license": "Open Government Licence – British Columbia",
     "description": "Regional district (census division), municipality (census subdivision) and metro (CMA/CA) polygons, and dissemination-block representative points used to place DA populations on the hex grid."},
    {"id": "bc_coast", "title": "BC coastline polygons, 1:125,000 (NTS)", "publisher": "GeoBC",
     "url": "https://catalogue.data.gov.bc.ca/", "license": "Open Government Licence – British Columbia",
     "description": "Land outline of British Columbia, including islands, used for land/sea classification."},
    {"id": "gdp_cma", "title": "GDP at basic prices, by census metropolitan area (36-10-0468-01)", "publisher": "Statistics Canada",
     "url": "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=3610046801", "license": "Statistics Canada Open Licence",
     "description": "Current-dollar GDP of BC's CMAs. GDP for CAs and regional districts is estimated from their share of the provincial labour force and flagged as an estimate."},
    {"id": "gdp_prov", "title": "GDP at basic prices, by industry, provinces (36-10-0402-01)", "publisher": "Statistics Canada",
     "url": "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=3610040201", "license": "Statistics Canada Open Licence",
     "description": "British Columbia's total current-dollar GDP."},
    {"id": "pop_est", "title": "Population estimates, July 1, by CMA and CA, 2021 boundaries (17-10-0148-01)", "publisher": "Statistics Canada",
     "url": "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1710014801", "license": "Statistics Canada Open Licence",
     "description": "Annual population of each CMA/CA since 2001, for the city growth charts."},
    {"id": "etopo", "title": "ETOPO 2022 15 Arc-Second Global Relief Model", "publisher": "NOAA National Centers for Environmental Information",
     "url": "https://www.ncei.noaa.gov/products/etopo-global-relief-model", "license": "Public domain (U.S. Government work)",
     "description": "Land elevation and ocean depth (~450 m) behind hex elevation, hills/mountains/peaks, and the coast/ocean split."},
    {"id": "landcover", "title": "2020 Land Cover of Canada (30 m)", "publisher": "Natural Resources Canada / Canada Centre for Remote Sensing",
     "url": "https://open.canada.ca/data/en/dataset/ee1580ab-a23d-4f86-a09b-79763677eb47", "license": "Open Government Licence – Canada",
     "description": "Forest types, shrubland, grassland, alpine tundra, wetland, cropland, urban, barren and glacier shares of every hex, read at its 240 m level."},
    {"id": "natural_earth", "title": "Natural Earth 1:10m (admin-1, lakes, rivers, roads)", "publisher": "Natural Earth",
     "url": "https://www.naturalearthdata.com/", "license": "Public domain",
     "description": "Neighbouring provinces and states, lakes, river centrelines, and main highways and ferry routes (North America roads supplement)."},
    {"id": "fwa", "title": "Freshwater Atlas: lakes and rivers (polygons)", "publisher": "GeoBC",
     "url": "https://catalogue.data.gov.bc.ca/dataset/freshwater-atlas-lakes", "license": "Open Government Licence – British Columbia",
     "description": "True shapes of BC lakes of 1 km² or more and of the wide river channels (Fraser, Columbia, Skeena, Peace and others), drawn as water."},
    {"id": "parks", "title": "National parks (CLAB) and provincial parks; Parks Canada attendance 2024–25", "publisher": "Natural Resources Canada / BC Parks via BC Data Catalogue; Parks Canada",
     "url": "https://open.canada.ca/data/en/dataset/59fb63af-67ae-4495-9c05-d121360aaeb4", "license": "Open Government Licence – Canada; Open Government Licence – British Columbia",
     "description": "Park boundaries for the wonders, and visitor counts for Parks Canada's places in BC."},
    {"id": "dra", "title": "Digital Road Atlas (DRA) – Master Partially-Attributed Roads", "publisher": "GeoBC",
     "url": "https://catalogue.data.gov.bc.ca/dataset/digital-road-atlas-dra-master-partially-attributed-roads", "license": "Open Government Licence – British Columbia",
     "description": "Freeways, highways and ferry routes in BC, with each segment marked as road, bridge, tunnel or snowshed, plus surface and lane count. Roads outside BC come from Natural Earth."},
    {"id": "airports", "title": "OurAirports; Air passenger traffic at Canadian airports (23-10-0253)", "publisher": "OurAirports; Statistics Canada",
     "url": "https://ourairports.com/data/", "license": "Public domain (OurAirports); Statistics Canada Open Licence",
     "description": "Airport names, codes and positions, with passengers enplaned per airport."},
    {"id": "ghsl", "title": "GHS-BUILT-H: average net building height, 2018 (R2023A, 100 m)", "publisher": "European Commission, Joint Research Centre (GHSL)",
     "url": "https://human-settlement.emergency.copernicus.eu/ghs_buH2023.php", "license": "CC BY 4.0",
     "description": "Measured building heights behind the settlement sprites: each hex's typical tall-building height (90th percentile of built 100 m cells) sets how tall its buildings are drawn, and its built share sets how many."},
    {"id": "nacei", "title": "North American Cooperation on Energy Information: power plants", "publisher": "Natural Resources Canada",
     "url": "https://open.canada.ca/data/en/dataset/76f9ee8e-a8ef-4e40-bb35-b2c4b5dd2d3d", "license": "Open Government Licence – Canada",
     "description": "Renewable plants of 1 MW or more and all plants of 100 MW or more (2017): hydro dams, gas plants, wind farms, biomass."},
    {"id": "minfile", "title": "MINFILE mineral occurrence database (producers)", "publisher": "BC Geological Survey",
     "url": "https://minfile.gov.bc.ca/", "license": "Open Government Licence – British Columbia",
     "description": "Producing metal and coal mines."},
    {"id": "mills", "title": "Major primary timber processing facilities", "publisher": "BC Ministry of Forests",
     "url": "https://catalogue.data.gov.bc.ca/", "license": "Open Government Licence – British Columbia",
     "description": "Operating sawmills, pulp and paper mills, pellet, plywood, veneer and OSB plants with capacities."},
    {"id": "cfaf", "title": "Canadian Freight Analysis Framework: origin and destination of shipments (23-10-0142)", "publisher": "Statistics Canada",
     "url": "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=2310014201", "license": "Statistics Canada Open Licence",
     "description": "Value, weight and tonne-kilometres of freight shipped by for-hire truck, rail and air between the Vancouver CMA, the rest of BC, other Canadian regions and the United States and Mexico, by commodity group (2017). Marine and pipeline flows are not included."},
    {"id": "osm_military", "title": "OpenStreetMap: military land in British Columbia", "publisher": "© OpenStreetMap contributors",
     "url": "https://www.openstreetmap.org/copyright", "license": "Open Database License (ODbL)",
     "description": "Mapped boundaries of Department of National Defence land (landuse=military and military=* areas): bases and their parcels, armouries, training areas and ranges. Community-mapped, not an official inventory."},
    {"id": "caf_census", "title": "Canadian military experience, 2021 Census (98-10-0141 and 98-10-0142)", "publisher": "Statistics Canada",
     "url": "https://www150.statcan.gc.ca/n1/en/subjects/society_and_community/canadian_military_experience", "license": "Statistics Canada Open Licence",
     "description": "Currently serving members (Regular Force and Primary Reserve) and Veterans aged 17 and over in private households, for BC and its CMAs and CAs, counted where they live."},
    {"id": "bcer_wells", "title": "Oil and gas well surface locations", "publisher": "BC Energy Regulator",
     "url": "https://catalogue.data.gov.bc.ca/", "license": "Open Government Licence – British Columbia",
     "description": "Active producing gas and oil wells, grouped into gas-field hexes."},
    {"id": "crime_csi", "title": "Crime severity index and weighted clearance rates, police services in British Columbia (35-10-0063)", "publisher": "Statistics Canada",
     "url": "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=3510006301", "license": "Statistics Canada Open Licence",
     "description": "Police-reported crime weighted by seriousness (Canada 2006 = 100), overall and violent, for each municipal police service and RCMP detachment (municipal and rural parts), from the Uniform Crime Reporting Survey."},
    {"id": "police_jurisdictions", "title": "Police Jurisdiction Boundaries", "publisher": "BC Ministry of Public Safety and Solicitor General",
     "url": "https://catalogue.data.gov.bc.ca/dataset/police-jurisdiction-boundaries", "license": "Access Only (BC Data Catalogue)",
     "description": "Areas policed by each RCMP detachment and municipal police department. Used only to tell which detachment polices each rural hex; the boundaries are not redistributed."},
    {"id": "bchydro_outages", "title": "BC Hydro current power outages", "publisher": "BC Hydro",
     "url": "https://www.bchydro.com/power-outages/app/outage-list.html", "license": "BC Hydro website terms of use",
     "description": "Live outages with the area affected, customers out, cause and crew status, fetched from BC Hydro's outage map every few minutes and cached by this site's Worker."},
]


def path(key: str) -> Path:
    if key == "landcover":
        return Path("/vsicurl/" + LANDCOVER_URL)  # type: ignore[return-value]
    if key == "etopo":
        return RAW / "etopo" / "bc_etopo15.tif"
    if key == "provinces":
        return RAW / FILES["ne_admin1"]["file"]
    f = RAW / FILES[key]["file"]
    if f.suffix == ".zip" and key.startswith("ne_"):
        return Path(f"zip://{f}")  # geopandas reads zipped shapefiles
    return f


def sdmx(key: str, chars: dict | None = None) -> pd.DataFrame:
    """Profile CSV → wide table indexed by ALT_GEO_CODE (str), columns = our CHAR names (or `chars`)."""
    df = pd.read_csv(path(key), dtype={"ALT_GEO_CODE": str, "PROV_TERR": str}, low_memory=False)
    if "PROV_TERR" in df.columns:
        df = df[(df["PROV_TERR"].astype(str).str.zfill(2) == "59") | (df["ALT_GEO_CODE"] == "59")]
    inv = {v: k for k, v in (chars or CHAR).items()}
    df = df[df["CHARACTERISTIC"].isin(inv.keys())]
    w = df.pivot_table(index="ALT_GEO_CODE", columns="CHARACTERISTIC", values="OBS_VALUE", aggfunc="first")
    w.columns = [inv[c] for c in w.columns]
    return w


def load_da_points() -> pd.DataFrame:
    """DA populations spread evenly over each DA's dissemination-block representative points (BC Albers m)."""
    from common import to_3005
    blocks = json.loads(path("dissemination_blocks").read_text())["features"]
    rows = [(str(f["properties"]["DISSEMINATION_AREA_ID"]), f["properties"]["REP_PNT_LONGITUDE"], f["properties"]["REP_PNT_LATITUDE"]) for f in blocks]
    db = pd.DataFrame(rows, columns=["da", "lon", "lat"]).dropna()
    da = pd.read_csv(path("profile_da"), dtype={"ALT_GEO_CODE": str}, usecols=["ALT_GEO_CODE", "CHARACTERISTIC", "OBS_VALUE"])
    da = da[da["CHARACTERISTIC"] == 1].set_index("ALT_GEO_CODE")["OBS_VALUE"]
    db["n"] = db.groupby("da")["da"].transform("size")
    db["pop"] = db["da"].map(da).fillna(0) / db["n"]
    e, n = to_3005("EPSG:4326").transform(db["lon"].to_numpy(float), db["lat"].to_numpy(float))
    db["e"], db["n"] = e, n
    missing = set(da.index[da.index.str.startswith("59")]) - set(db["da"])
    if missing:
        print(f"  {len(missing)} DAs had no block points (pop {da.loc[list(missing)].sum():,.0f} dropped)")
    return db[["e", "n", "pop"]]


def sources_json():
    return SOURCES
