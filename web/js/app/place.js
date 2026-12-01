// Which map this page shows: British Columbia (the default) or the national overview (`?map=canada`).
// Each map has its own data folder in the same data contracts; the national one has fewer optional files, so the
// extensions that need BC-only data are left out there.
const MAPS = {
  bc: {
    id: "bc", dataDir: "data/", name: "British Columbia", short: "BC",
    state: { one: "regional district", many: "regional districts", One: "Regional district", Many: "Regional districts", code: "census division" },
    noCities: "No municipality of 5,000 or more people in this regional district.",
    title: "Canada Civ — British Columbia as a strategy-game map",
    switchTo: { label: "Canada", href: "./?map=canada", title: "Open the map of all of Canada" },
  },
  canada: {
    id: "canada", dataDir: "data/canada/", name: "Canada", short: "Canada",
    state: { one: "province or territory", many: "provinces and territories", One: "Province or territory", Many: "Provinces and territories", code: "province code" },
    noCities: "No census metropolitan area or agglomeration in this territory.",
    title: "Canada Civ — Canada as a strategy-game map",
    switchTo: { label: "BC", href: "./", title: "Open the detailed map of British Columbia" },
    // optional data files this map has; any other is treated as absent (no request, loads as null)
    data: new Set(["lenses", "sources", "states"]),
    skipExtensions: ["cityView", "advisors", "outages"],
  },
};

const id = new URLSearchParams(location.search).get("map");
export const PLACE = MAPS[id] || MAPS.bc;
