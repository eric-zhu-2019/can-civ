// Live BC Hydro power outages: a "Power outages" switch in the Map layers menu (off by default, `#layers=…,outages`).
// While it is on, the page asks the site's Worker for api/outages (BC Hydro's outage map feed, cached at the edge for
// two minutes; see worker/index.js) and asks again every REFRESH_MS while the tab is visible. Each outage is drawn as
// its affected area (from the region view in) and a marker sized by customers out; hovering one shows its details.
//
// Feed coordinates are lon/lat; world.json `projection` gives the offsets that turn BC Albers metres into map units.
import { drawIcon } from "../../icons.js";
import { esc, int } from "../../format.js";

const REFRESH_MS = 3 * 60 * 1000;
const Z = 86; // above trade routes (85), under district names
const TZ = "America/Vancouver";

// --- BC Albers (EPSG:3005): NAD83 / GRS80, standard parallels 50° and 58.5°, origin 45°N 126°W, false easting 1,000,000 m
const A = 6378137, F = 1 / 298.257222101, E2 = 2 * F - F * F, E = Math.sqrt(E2);
const rad = Math.PI / 180;
const qOf = (p) => { const s = Math.sin(p); return (1 - E2) * (s / (1 - E2 * s * s) - (1 / (2 * E)) * Math.log((1 - E * s) / (1 + E * s))); };
const mOf = (p) => { const s = Math.sin(p); return Math.cos(p) / Math.sqrt(1 - E2 * s * s); };
const P1 = 50 * rad, P2 = 58.5 * rad, P0 = 45 * rad, L0 = -126 * rad;
const M1 = mOf(P1), M2 = mOf(P2), Q1 = qOf(P1), Q2 = qOf(P2);
const N = (M1 * M1 - M2 * M2) / (Q2 - Q1), C = M1 * M1 + N * Q1, RHO0 = (A * Math.sqrt(C - N * qOf(P0))) / N;

/** lon/lat (degrees) → BC Albers [easting, northing] metres. */
export function bcAlbers(lon, lat) {
  const rho = (A * Math.sqrt(C - N * qOf(lat * rad))) / N, th = N * (lon * rad - L0);
  return [1e6 + rho * Math.sin(th), RHO0 - rho * Math.cos(th)];
}

const fmtTime = (ms) => (ms ? new Date(ms).toLocaleString("en-CA", { timeZone: TZ, month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "");
const ago = (ms) => {
  const min = Math.round((Date.now() - ms) / 60000);
  if (min < 60) return `${min} min ago`;
  const h = Math.floor(min / 60);
  return h < 48 ? `${h} h ${min % 60} min ago` : `${Math.round(h / 24)} days ago`;
};

export function install(app) {
  const pr = app.data.world?.projection;
  if (pr?.crs !== "EPSG:3005") {
    console.info("outages: world.json has no BC Albers projection; layer not added");
    return;
  }
  const K = app.data.world.units_per_km;
  const toMap = (lon, lat) => {
    const [e, n] = bcAlbers(lon, lat);
    return [((e - pr.x_offset_m) / 1000) * K, ((pr.y_offset_m - n) / 1000) * K];
  };

  const st = { on: false, items: [], fetched: 0, error: null, version: 0, timer: null, inflight: null };

  function prepare(raw) {
    return raw.filter((o) => Number.isFinite(o.longitude) && Number.isFinite(o.latitude)).map((o) => {
      const [x, y] = toMap(o.longitude, o.latitude);
      let path = null, bbox = [x, y, x, y];
      const p = o.polygon;
      if (Array.isArray(p) && p.length >= 6) {
        path = new Path2D();
        for (let k = 0; k + 1 < p.length; k += 2) {
          const [px, py] = toMap(p[k], p[k + 1]);
          if (k === 0) path.moveTo(px, py); else path.lineTo(px, py);
          bbox = [Math.min(bbox[0], px), Math.min(bbox[1], py), Math.max(bbox[2], px), Math.max(bbox[3], py)];
        }
        path.closePath();
      }
      return { data: o, x, y, path, bbox, n: o.numCustomersOut || 0, planned: /planned/i.test(o.cause || "") };
    }).sort((a, b) => b.n - a.n); // big ones first in the list (drawn last, on top)
  }

  async function refresh() {
    if (st.inflight) return st.inflight;
    st.inflight = (async () => {
      try {
        const r = await fetch("api/outages", { cache: "no-cache" });
        const d = await r.json().catch(() => ({}));
        if (!r.ok || !Array.isArray(d.items)) throw new Error(d.error || `HTTP ${r.status}`);
        st.items = prepare(d.items);
        st.fetched = d.fetched || Date.now();
        st.error = null;
      } catch (e) {
        st.error = String(e.message || e);
        console.warn("outages: could not load BC Hydro outages", e);
      } finally {
        st.inflight = null;
        st.version++;
        addToggle();
        app.requestDraw();
      }
    })();
    return st.inflight;
  }

  function schedule() {
    clearInterval(st.timer);
    st.timer = null;
    if (!st.on) return;
    st.timer = setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
  }
  document.addEventListener("visibilitychange", () => {
    if (st.on && !document.hidden && Date.now() - st.fetched > REFRESH_MS) refresh();
  });

  // marker size (css px) from customers out: 1 customer ≈ 14 px, 5,000+ ≈ 34 px; grows a little with zoom
  const markerPx = (n, Rpx) => Math.min(34, 13 + 3 * Math.log10(1 + n) * 1.6) * Math.min(1.25, 0.85 + Rpx / 160);

  const layer = {
    id: "outages", z: Z, minRpx: 0,
    visible: () => st.on && st.items.length > 0,
    sig: () => `v${st.version}`,
    snapshot: false,
    draw(ctx, vp, w, o) {
      const s = vp.s, pad = 40 / s;
      const shown = st.items.filter((it) => it.bbox[2] > vp.x0 - pad && it.bbox[0] < vp.x1 + pad && it.bbox[3] > vp.y0 - pad && it.bbox[1] < vp.y1 + pad);
      // affected areas, once they are big enough to see
      for (const it of shown) {
        if (!it.path || (it.bbox[2] - it.bbox[0]) * s < 3) continue;
        ctx.fillStyle = it.planned ? "rgba(240,170,40,.28)" : "rgba(214,52,52,.3)";
        ctx.fill(it.path);
        ctx.strokeStyle = it.planned ? "rgba(190,120,20,.95)" : "rgba(170,28,28,.95)";
        ctx.lineWidth = 1.4 / s;
        ctx.stroke(it.path);
      }
      o.screen();
      for (let k = shown.length - 1; k >= 0; k--) {
        const it = shown[k];
        const [sx, sy] = o.toScreen(it.x, it.y);
        drawIcon(ctx, "t-outage", sx, sy, markerPx(it.n, o.Rpx), { bg: it.planned ? "#a8741c" : "#b02a2a" });
      }
      o.world();
    },
    hit(x, y, Rpx) {
      const s = Rpx / w0R;
      let best = null, bd = Infinity;
      for (const it of st.items) {
        const r = markerPx(it.n, Rpx) / 2 / s;
        const d = Math.hypot(it.x - x, it.y - y);
        if (d < r && d < bd) { best = it; bd = d; }
      }
      if (!best) {
        // inside an affected area?
        const probe = document.createElement("canvas").getContext("2d");
        best = st.items.find((it) => it.path && x >= it.bbox[0] && x <= it.bbox[2] && y >= it.bbox[1] && y <= it.bbox[3] && probe.isPointInPath(it.path, x, y)) || null;
      }
      return best ? { kind: "outage", data: best } : null;
    },
    tooltip(hit) {
      const it = hit.data, o = it.data;
      const lines = [
        `<b>⚡ Power outage · ${esc(o.municipality || "")}</b>`,
        o.area ? esc(o.area) : "",
        `<b>${int(it.n)}</b> customer${it.n === 1 ? "" : "s"} out · ${esc(o.cause || "cause not given")}`,
        o.dateOff ? `Off since ${esc(fmtTime(o.dateOff))} (${esc(ago(o.dateOff))})` : "",
        o.crewStatusDescription ? `Crew: ${esc(o.crewStatusDescription)}${o.showEta && o.crewEta ? `, arriving about ${esc(fmtTime(o.crewEta))}` : ""}` : "",
        o.showEtr && o.crewEtr ? `Power expected back about ${esc(fmtTime(o.crewEtr))}` : "",
        `<span class="muted">BC Hydro, updated ${esc(fmtTime(o.lastUpdated || st.fetched))} Pacific time.</span>`,
      ];
      return lines.filter(Boolean).join("<br>");
    },
  };
  const w0R = app.w.grid.R; // hex radius in map units: Rpx / R = pixels per map unit
  app.registerStaticLayer(layer);

  function addToggle() {
    const total = st.items.reduce((a, it) => a + it.n, 0);
    const status = !st.fetched && !st.error ? "Live from BC Hydro; refreshes every 3 minutes"
      : st.error ? `BC Hydro's outage feed could not be reached (${st.error})`
      : `${st.items.length} outage${st.items.length === 1 ? "" : "s"}, ${int(total)} customers out, as of ${fmtTime(st.fetched)} Pacific. Refreshes every 3 minutes.`;
    app.ui.addMapToggle({
      id: "outages", label: st.on && st.fetched && !st.error ? `Power outages (${st.items.length})` : "Power outages",
      icon: "t-outage", default: false, title: status,
      get: () => st.on,
      set: (v) => {
        const was = st.on;
        st.on = !!v;
        if (st.on && !was) refresh();
        if (st.on !== was) schedule();
        app.requestDraw();
      },
    });
  }
  addToggle();

  app.outages = { state: st, refresh, toMap }; // for debugging
}
