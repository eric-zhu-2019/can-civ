// Serves the static site in web/ under the /canciv/ path (https://j3ai.dev/canciv/). The site uses relative URLs,
// so it only needs the trailing slash: /canciv redirects to /canciv/, and /canciv/x is served from the asset x.
// www.j3ai.dev redirects to the same path on j3ai.dev, and the j3ai.dev root redirects to /canciv/. Other requests
// (the workers.dev root) are served as is.
const PREFIX = "/canciv";
// Live BC Hydro outages for the "Power outages" map layer. BC Hydro's outage map feed sends no CORS headers, so the
// page asks this Worker (api/outages, relative to the site) and the Worker fetches the feed, keeping only the fields the
// map uses. Cloudflare's cache holds the feed for OUTAGE_TTL seconds, so BC Hydro sees at most one request per
// edge location per TTL whatever the traffic.
const OUTAGE_FEED = "https://www.bchydro.com/power-outages/app/outages-map-data.json";
const OUTAGE_TTL = 120;
const OUTAGE_FIELDS = ["id", "municipality", "area", "cause", "numCustomersOut", "crewStatusDescription", "crewEta", "crewEtr",
  "showEta", "showEtr", "dateOff", "lastUpdated", "regionName", "latitude", "longitude", "polygon"];

async function outages() {
  const headers = { "content-type": "application/json; charset=utf-8", "cache-control": `public, max-age=${OUTAGE_TTL / 2}` };
  try {
    const r = await fetch(OUTAGE_FEED, {
      headers: { accept: "application/json", "user-agent": "bc-civ-map (outage layer)" },
      cf: { cacheTtl: OUTAGE_TTL, cacheEverything: true },
    });
    if (!r.ok) throw new Error(`feed answered ${r.status}`);
    const list = await r.json();
    if (!Array.isArray(list)) throw new Error("feed is not a list");
    const items = list.map((o) => Object.fromEntries(OUTAGE_FIELDS.map((k) => [k, o[k] ?? null])));
    return new Response(JSON.stringify({ fetched: Date.now(), source: "BC Hydro", items }), { headers });
  } catch (e) {
    return new Response(JSON.stringify({ error: String(e.message || e) }), { status: 502, headers: { ...headers, "cache-control": "no-store" } });
  }
}
const ROOT_REDIRECT_HOSTS = new Set(["j3ai.dev"]);

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.hostname === "www.j3ai.dev") {
      url.hostname = "j3ai.dev";
      return Response.redirect(url.toString(), 301);
    }
    if (url.pathname === "/" && ROOT_REDIRECT_HOSTS.has(url.hostname)) {
      url.pathname = PREFIX + "/";
      return Response.redirect(url.toString(), 302); // temporary, so the root can host something else later
    }
    if (url.pathname === PREFIX) {
      url.pathname = PREFIX + "/";
      return Response.redirect(url.toString(), 301);
    }
    if (url.pathname === PREFIX + "/api/outages" || url.pathname === "/api/outages") return outages();
    if (url.pathname.startsWith(PREFIX + "/")) {
      url.pathname = url.pathname.slice(PREFIX.length);
      return env.ASSETS.fetch(new Request(url, request));
    }
    return env.ASSETS.fetch(request);
  },
};
