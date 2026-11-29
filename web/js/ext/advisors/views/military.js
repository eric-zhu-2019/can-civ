// Military advisor ("General"), BC edition: Department of National Defence land mapped in OpenStreetMap (bases,
// armouries, training areas), serving members and Veterans by CMA/CA (2021 Census), and garrison cities.
import { esc, fin, el as mk } from "../core/util.js";
import { int, pct, count3 } from "../core/fmt.js";
import { sizeLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, chips, segmented, sourcesHtml } from "../core/view.js";
import { rowsHighlight, extendData } from "../core/data.js";
import { frameBox, focusPoint } from "../core/frame.js";

// Original colours per component (service hues; reserve = lighter).
const COMP_COLOR = {
  navy: "#3f6fc2", air_force: "#6fb3e0", army: "#7d9a46",
  navy_reserve: "#8aa6db", army_reserve: "#a8bd78", other: "#9a9aa8",
};
const COMP_SHORT = { navy: "Navy", air_force: "Air Force", army: "Army", navy_reserve: "Naval Res.", army_reserve: "Army Res.", other: "Other" };
const COMP_GROUPS = [
  { id: "regular", label: "Regular Force", ids: ["navy", "air_force", "army"] },
  { id: "reserve", label: "Reserve", ids: ["navy_reserve", "army_reserve"] },
];
const TIER_LABEL = { major: "Major", base: "Base", site: "Site" };
const AREA_CAP = 50; // km²: circles stop growing here (Camp Chilcotin is 400+ km²)

export async function mount(ctx) {
  const { app, data, el, link } = ctx;
  await extendData(data, ["military"]);
  const mil = app.data.military;
  if (!mil) {
    el.innerHTML = `<p class="adv-empty pad">military.json is not built, so the General has nothing to report.</p>`;
    return {};
  }
  const { states: stLevel, metros } = data.levels;
  const comps = (mil.components || []).map((c) => ({ ...c, color: COMP_COLOR[c.id] || "#9a9aa8", short: COMP_SHORT[c.id] || c.name }));
  const compById = new Map(comps.map((c) => [c.id, c]));
  const insts = (mil.installations || []).map((it, i) => ({ ...it, key: it.id || String(i) }));
  const instByKey = new Map(insts.map((it) => [it.key, it]));
  const nat = mil.national || {};
  const vint = mil.vintage || {};
  const stateIdx = (abbr) => stLevel.byKey.get(abbr)?.ref ?? null;
  const stateName = (abbr) => stLevel.byKey.get(abbr)?.name || abbr;
  const cityName = (id) => metros.byKey.get(id)?.name || "";
  const instCells = (it) => (it.cells && it.cells.length ? it.cells : it.cell != null ? [it.cell] : []);
  const cellInst = new Map();
  for (const it of insts) for (const c of it.cells || []) if (!cellInst.has(c)) cellInst.set(c, it);
  const cellRange = new Map();
  for (const r of mil.ranges || []) for (const c of r.cells || []) if (!cellRange.has(c)) cellRange.set(c, r);

  const st = { comps: new Set(comps.map((c) => c.id)), tier: "big", state: null };

  // --- headline -------------------------------------------------------------------------------------------------
  const totalArea = insts.reduce((s, it) => s + (it.area_km2 || 0), 0);
  el.insertAdjacentHTML("beforeend", tiles([
    { label: "Serving members", value: count3(nat.serving), sub: `${pct(nat.serving_share, 2)} of BC residents 17+ · 2021 Census`, color: "#a9c3d6" },
    { label: "Veterans", value: count3(nat.veterans), sub: `${pct(nat.veteran_share)} of residents 17+` },
    { label: "Defence sites", value: int(insts.length), sub: `${count3(totalArea)} km² mapped` },
  ]) + `<p class="adv-callout">No headcount or spending is published for individual bases, so the map sizes them by the land inside their boundary. Census counts are where members and Veterans live.</p>`);

  // --- installations --------------------------------------------------------------------------------------------
  const iBody = section(el, {
    title: "Defence sites", kicker: esc(vint.installations || "OpenStreetMap"),
    note: `Department of National Defence land as mapped in OpenStreetMap: circle area follows the land inside the boundary (capped at ${int(AREA_CAP)} km²). ${esc(mil.rules?.tier || "")}`,
  });
  const counts = new Map();
  for (const it of insts) counts.set(it.component, (counts.get(it.component) || 0) + 1);
  const compChips = chips(iBody, {
    label: "Services",
    items: comps.filter((c) => counts.get(c.id)).map((c) => ({ key: c.id, label: c.short, color: c.color, count: counts.get(c.id) })),
    onChange: (on) => { st.comps = on; apply(); },
  });
  const qRow = mk("div", "adv-row");
  qRow.innerHTML = COMP_GROUPS.map((g) => `<button type="button" class="adv-mini" data-g="${g.id}">${esc(g.label)}</button>`).join("") + `<button type="button" class="adv-mini" data-g="all">All</button>`;
  iBody.appendChild(qRow);
  qRow.addEventListener("click", (e) => {
    const g = e.target.closest("[data-g]")?.dataset.g;
    if (!g) return;
    st.comps = g === "all" ? new Set(comps.map((c) => c.id)) : new Set(COMP_GROUPS.find((x) => x.id === g).ids);
    compChips.set(st.comps);
    apply();
  });
  const tRow = mk("div", "adv-row");
  iBody.appendChild(tRow);
  segmented(tRow, {
    label: "Size", value: st.tier,
    options: [{ value: "major", label: "Major" }, { value: "big", label: "Major & bases" }, { value: "all", label: "Every site" }],
    onChange: (v) => { st.tier = v; apply(); },
  });
  const stateChip = mk("div", "adv-row adv-filterbar");
  iBody.appendChild(stateChip);
  stateChip.addEventListener("click", (e) => { if (e.target.closest("[data-clear-state]")) setState(null); });
  const legend = mk("div");
  legend.innerHTML = sizeLegend([1, 10, AREA_CAP], (v) => 14 * Math.sqrt(v / AREA_CAP), (v) => `${int(v)} km²`, "Circle area = land inside the boundary");
  iBody.appendChild(legend);
  const instTable = createTable(iBody, {
    caption: "Defence sites", search: "Search sites, cities, districts", rank: true, maxHeight: 280,
    searchText: (r) => `${r.name} ${cityName(r.cbsa)} ${stateName(r.state)} ${compById.get(r.component)?.name || ""}`,
    columns: [
      { key: "name", label: "Site", align: "l", width: "minmax(0,1.9fr)", value: (r) => r.name, html: (r) => `<i class="dot" style="background:${esc(compById.get(r.component)?.color || "#999")}"></i>${esc(r.name)}`, tip: (r) => `${r.name} · ${compById.get(r.component)?.name || r.component}${r.parts?.length ? ` · with ${r.parts.join(", ")}` : ""}` },
      { key: "component", label: "Service", align: "l", width: "minmax(0,.8fr)", hideBelow: 400, value: (r) => compById.get(r.component)?.short, text: (r) => compById.get(r.component)?.short || r.component },
      { key: "tier", label: "Tier", align: "l", width: "46px", value: (r) => ({ major: 0, base: 1, site: 2 })[r.tier], text: (r) => TIER_LABEL[r.tier] || r.tier },
      { key: "place", label: "Where", align: "l", width: "minmax(0,.9fr)", hideBelow: 360, value: (r) => cityName(r.cbsa) || stateName(r.state), text: (r) => cityName(r.cbsa) || stateName(r.state), title: "The city on the map, else the regional district" },
      { key: "area", label: "Area", width: "minmax(0,.7fr)", value: (r) => r.area_km2, text: (r) => (fin(r.area_km2) ? (r.area_km2 < 1 ? `${int(r.area_km2 * 100)} ha` : `${count3(r.area_km2)} km²`) : "–"), title: "Land inside the mapped boundary" },
    ],
    rows: [], sort: { key: "area", dir: "desc" },
    onHover: (r) => {
      link.hover(r ? { cells: new Set(instCells(r)), label: r.name } : null);
      bubbles.setHot(r ? r.key : null);
    },
    onClick: (r) => flyTo(r),
  });
  function flyTo(r) {
    if (r.cells && r.cells.length > 2) {
      const b = app.highlightBounds({ cells: new Set(r.cells) });
      if (b) return frameBox(app, b, { pad: 60, maxScale: 3 });
    }
    focusPoint(app, r.x, r.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3)));
  }

  // --- serving members and Veterans by CMA / CA -----------------------------------------------------------------
  const aBody = section(el, {
    title: "Serving members and Veterans",
    note: "Canadian Armed Forces members (Regular Force and Primary Reserve) and Veterans among residents 17+ in private households, by census metropolitan area and agglomeration, counted where they live (2021 Census, 98-10-0141 and 98-10-0142). Hover a row to see its cities.",
  });
  const areas = (mil.areas || []).map((a) => ({ ...a, key: a.id, rows: (a.cities || []).map((id) => metros.byKey.get(id)).filter(Boolean) }));
  const areaOfCity = new Map();
  for (const a of areas) for (const id of a.cities || []) areaOfCity.set(id, a);
  const aTable = createTable(aBody, {
    caption: "Serving members and Veterans by CMA and CA", rank: true, maxHeight: 280, search: "Search areas",
    searchText: (a) => a.name,
    columns: [
      { key: "name", label: "Area", align: "l", width: "minmax(0,1.6fr)", value: (a) => a.name, html: (a) => `${esc(a.name)} <span class="sub">${esc(a.kind)}</span>` },
      { key: "serving", label: "Serving", value: (a) => a.serving, text: (a) => count3(a.serving), title: "Currently serving members (Regular Force and Primary Reserve)" },
      { key: "serving_share", label: "Share", value: (a) => a.serving_share, text: (a) => pct(a.serving_share, 2), title: "Serving members among residents 17+", bar: { max: Math.max(...areas.map((a) => a.serving_share || 0), 0.01), color: "rgba(135,150,171,.35)" } },
      { key: "veterans", label: "Veterans", value: (a) => a.veterans, text: (a) => count3(a.veterans) },
      { key: "veteran_share", label: "Share", value: (a) => a.veteran_share, text: (a) => pct(a.veteran_share), title: "Veterans among residents 17+" },
    ],
    rows: areas, sort: { key: "serving_share", dir: "desc" },
    onHover: (a) => link.hover(a && a.rows.length ? rowsHighlight(metros, a.rows) : null),
    onClick: (a) => { if (a.rows[0]) metros.focus(a.rows[0]); },
  });

  // --- garrisons ------------------------------------------------------------------------------------------------
  const gBody = section(el, { title: "Garrison cities", note: esc(mil.rules?.encampment || mil.rule || "") });
  const garrisons = Object.entries(mil.cities || {}).map(([id, c]) => ({ ...c, key: id, row: metros.byKey.get(id), areaName: areas.find((a) => a.id === c.area)?.name || "" })).filter((g) => g.row);
  const gTable = createTable(gBody, {
    caption: "Garrison cities", rank: true, maxHeight: 220,
    columns: [
      { key: "name", label: "City", align: "l", width: "minmax(0,1.4fr)", value: (g) => g.row.name, html: (g) => `${esc(g.row.name)} <span class="sub">${esc(g.areaName)}</span>`, tip: (g) => `${g.row.name}: ${(g.installations || []).map((id) => instByKey.get(id)?.name || id).join(", ")}` },
      { key: "tier", label: "Tier", align: "l", width: "minmax(0,.8fr)", value: (g) => (g.tier === "fortress" ? 0 : 1), text: (g) => `${g.tier === "fortress" ? "Fortress" : "Garrison"}${g.naval ? " ⚓" : ""}` },
      { key: "sites", label: "Sites", value: (g) => g.installation_count, text: (g) => int(g.installation_count), title: "Major and base installations in the city" },
      { key: "share", label: "Serving", value: (g) => g.share, text: (g) => pct(g.share, 2), title: "Serving members among residents 17+ of the city's CMA/CA" },
    ],
    rows: garrisons, sort: { key: "share", dir: "desc" },
    onHover: (g) => link.hover(g ? rowsHighlight(metros, [g.row]) : null),
    onClick: (g) => metros.focus(g.row),
  });
  gBody.insertAdjacentHTML("beforeend", `<p class="adv-note">⚓ naval: the city's qualifying Navy sites outweigh its Army and Air Force ones (a major site counts 4, a base 1). The share is the whole CMA's or CA's, so every qualifying city in Greater Victoria shows the same figure.</p>`);

  // --- ranges ---------------------------------------------------------------------------------------------------
  const rBody = section(el, { title: "Training areas and ranges", note: esc(mil.rules?.ranges || "") });
  const ranges = (mil.ranges || []).map((r) => ({ ...r, key: r.id }));
  const rTable = createTable(rBody, {
    caption: "Largest training areas", rank: true, maxHeight: 240,
    columns: [
      { key: "name", label: "Area", align: "l", width: "minmax(0,2fr)", value: (r) => r.name, html: (r) => `<i class="dot" style="background:${esc(compById.get(r.component)?.color || "#999")}"></i>${esc(r.name)}` },
      { key: "district", label: "District", align: "l", width: "minmax(0,1fr)", hideBelow: 360, value: (r) => stateName(r.state), text: (r) => stateName(r.state) },
      { key: "area", label: "Area", width: "minmax(0,.9fr)", value: (r) => r.area_km2, text: (r) => `${count3(r.area_km2)} km²`, bar: { max: Math.max(...ranges.map((r) => r.area_km2 || 0), 1), color: "rgba(194,74,62,.3)" } },
    ],
    rows: ranges, sort: { key: "area", dir: "desc" },
    onHover: (r) => link.hover(r ? { cells: new Set(r.cells || []), dimOthers: true, color: "#f09a7f", label: r.name } : null),
    onClick: (r) => { const it = instByKey.get(r.id); if (it) flyTo(it); },
  });

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, mil.sources || ["osm_military", "caf_census"], [
    esc(mil.caveats || ""),
    esc(mil.rules?.components || ""),
    esc(mil.rules?.installations || ""),
    "Census counts include the Primary Reserve and are by place of residence: a sailor living in Langford counts for Victoria's CMA, not for the dockyard.",
  ].filter(Boolean)));

  // --- map ------------------------------------------------------------------------------------------------------
  const bubbles = ctx.bubbles("bases", {
    rMax: 14, minR: 2.6, alpha: 0.6,
    tip: (b) => {
      const it = b.it, c = compById.get(it.component);
      const where = cityName(it.cbsa) || stateName(it.state);
      return `<b>${esc(it.name)}</b><br>${esc(c?.name || it.component)} · ${esc(TIER_LABEL[it.tier] || it.tier)}${fin(it.area_km2) ? ` · ${it.area_km2 < 1 ? `${int(it.area_km2 * 100)} ha` : `${count3(it.area_km2)} km²`}` : ""}${where ? ` · ${esc(where)}` : ""}`;
    },
    onHover: (b) => {
      instTable.setHot(b ? b.key : null);
      link.hover(b && b.it.cells?.length ? { cells: new Set(b.it.cells), noBeacon: true } : null);
    },
    onClick: (b) => { instTable.setHot(b.key); flyTo(b.it); },
  });

  function visible() {
    return insts.filter((it) => st.comps.has(it.component) && (st.tier === "all" || it.tier === "major" || (st.tier === "big" && it.tier === "base")) && (!st.state || it.state === st.state));
  }
  function setState(abbr, fly = false) {
    st.state = abbr;
    apply();
    const i = abbr ? stateIdx(abbr) : null;
    if (i != null && fly) {
      const b = app.highlightBounds({ states: new Set([i]) });
      if (b) frameBox(app, b, { pad: 30, maxScale: 2.6 });
    }
  }
  function apply() {
    const vis = visible();
    instTable.setRows(vis);
    bubbles.set(vis.map((it) => ({ key: it.key, x: it.x, y: it.y, value: fin(it.area_km2) ? Math.min(AREA_CAP, it.area_km2) : 0, color: compById.get(it.component)?.color || "#999", it })), { vMax: AREA_CAP });
    const i = st.state ? stateIdx(st.state) : null;
    link.base(i != null ? { states: new Set([i]), dimOthers: true } : null);
    stateChip.innerHTML = st.state
      ? `<span class="adv-fchip">District: <b>${esc(stateName(st.state))}</b> · ${int(vis.length)} sites<button type="button" data-clear-state aria-label="Clear the district filter">✕</button></span>`
      : "";
  }
  apply();

  return {
    onMapHover(h) {
      const r = h.cell >= 0 ? cellRange.get(h.cell) : null;
      rTable.setHot(r ? r.id : null, !!r);
      const inst = h.item?.kind === "fort" ? instByKey.get(h.item.data?.id) : h.cell >= 0 ? cellInst.get(h.cell) : null;
      if (inst) instTable.setHot(inst.key);
      if (h.item?.kind === "range") rTable.setHot(h.item.data?.id ?? null);
      const m = h.cell >= 0 ? metros.rowAtCell(h.cell) : null;
      gTable.setHot(m && mil.cities?.[m.key] ? m.key : null, false);
      const a = m ? areaOfCity.get(m.key) : null;
      aTable.setHot(a ? a.key : null, false);
    },
    onMapClick(ev) {
      const fort = ev.item?.kind === "fort" ? instByKey.get(ev.item.data?.id) : null;
      if (fort) { instTable.setHot(fort.key); flyTo(fort); return true; }
      // A click on a regional district (not a city) filters the sites to it; a second click clears it.
      if (ev.city || ev.state == null) return false;
      const abbr = stLevel.rows[ev.state]?.key;
      if (!abbr) return false;
      setState(st.state === abbr ? null : abbr);
      return true;
    },
    onEscape() {
      if (st.state) { setState(null); return true; }
      return false;
    },
  };
}
