// Which map this page shows: Canada (the default) or British Columbia in detail (`?map=bc`).
// Each map has its own data folder in the same data contracts; the national one has fewer optional files, so the
// extensions that need BC-only data are left out there.
const MAPS = {
  bc: {
    id: "bc", dataDir: "data/", name: "British Columbia", short: "BC",
    state: { one: "regional district", many: "regional districts", One: "Regional district", Many: "Regional districts", code: "census division" },
    noCities: "No municipality of 5,000 or more people in this regional district.",
    title: "Canada Civ — British Columbia as a strategy-game map",
    switchTo: { label: "Canada", href: "./", title: "Open the map of all of Canada" },
  },
  canada: {
    id: "canada", dataDir: "data/canada/", name: "Canada", short: "Canada",
    state: { one: "province or territory", many: "provinces and territories", One: "Province or territory", Many: "Provinces and territories", code: "province code" },
    noCities: "No census metropolitan area or agglomeration in this territory.",
    title: "Canada Civ — Canada as a strategy-game map",
    switchTo: { label: "BC", href: "./?map=bc", title: "Open the detailed map of British Columbia" },
    // optional data files this map has; any other is treated as absent (no request, loads as null)
    data: new Set(["lenses", "sources", "states"]),
    skipExtensions: ["cityView", "advisors", "outages"],
  },
};

// Links shared before Canada became the default have no ?map= but point at the BC map. They are recognised by a BC
// municipality (7-digit code) or regional district (4-digit code) in the hash, and moved to ?map=bc.
function legacyBC() {
  const h = new URLSearchParams(location.hash.replace(/^#/, ""));
  return /^\d{7}$/.test(h.get("city") || "") || /^\d{4}$/.test(h.get("state") || "");
}

function pickMap() {
  const params = new URLSearchParams(location.search);
  const id = params.get("map");
  if (id === "bc" || (!id && legacyBC())) {
    if (id !== "bc") {
      params.set("map", "bc");
      try { history.replaceState(null, "", `${location.pathname}?${params}${location.hash}`); } catch { /* sandboxed */ }
    }
    return MAPS.bc;
  }
  return MAPS.canada;
}

export const PLACE = pickMap();
