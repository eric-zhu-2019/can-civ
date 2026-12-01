// Serves the static site in web/ under the /canciv/ path (https://j3ai.dev/canciv/). The site uses relative URLs,
// so it only needs the trailing slash: /canciv redirects to /canciv/, and /canciv/x is served from the asset x.
// www.j3ai.dev redirects to the same path on j3ai.dev, and the j3ai.dev root redirects to /canciv/. Other requests
// (robots.txt, sitemap.xml, the workers.dev root) are served from web/ as is.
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
const SITE = "https://j3ai.dev/canciv/";

// index.html carries the Canada map's title, description and share image. The BC map is the same page with ?map=bc,
// so for it the Worker rewrites those tags; search engines and link previews then see each map's own.
const BC_HEAD = {
  title: "Canada Civ — British Columbia as a strategy-game map",
  description: "Explore British Columbia as a Civ-style hex map: terrain, cities with yields, and lenses for population, income, home values, crime and more, built from the 2021 Census and other public data.",
  url: SITE + "?map=bc",
  ogTitle: "British Columbia as a strategy-game map",
  ogDescription: "British Columbia drawn like a 4X strategy map: hex terrain, cities with yields, lenses and resources, all from Canadian public data (Statistics Canada, NRCan, GeoBC, NOAA).",
  image: SITE + "img/og-bc.jpg",
  imageAlt: "Hex map of British Columbia with terrain, regional districts and resources",
};

function setAttr(attr, value) {
  return { element(el) { el.setAttribute(attr, value); } };
}

function bcPage(response) {
  const h = BC_HEAD;
  return new HTMLRewriter()
    .on("title", { element(el) { el.setInnerContent(h.title); } })
    .on('meta[name="description"]', setAttr("content", h.description))
    .on('link[rel="canonical"]', setAttr("href", h.url))
    .on('meta[property="og:url"]', setAttr("content", h.url))
    .on('meta[property="og:title"]', setAttr("content", h.ogTitle))
    .on('meta[name="twitter:title"]', setAttr("content", h.ogTitle))
    .on('meta[property="og:description"]', setAttr("content", h.ogDescription))
    .on('meta[name="twitter:description"]', setAttr("content", h.ogDescription))
    .on('meta[property="og:image"]', setAttr("content", h.image))
    .on('meta[name="twitter:image"]', setAttr("content", h.image))
    .on('meta[property="og:image:alt"]', setAttr("content", h.imageAlt))
    .transform(response);
}

// The workers.dev address serves the same site; keep it out of search results so j3ai.dev is the only copy.
function noindex(response) {
  const r = new Response(response.body, response);
  r.headers.set("x-robots-tag", "noindex");
  return r;
}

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
    if (url.pathname === PREFIX + "/" && url.searchParams.get("map") === "canada") {
      url.searchParams.delete("map"); // Canada is the default map now; the old link keeps working
      return Response.redirect(url.toString(), 301);
    }
    if (url.pathname === PREFIX + "/api/outages" || url.pathname === "/api/outages") return outages();
    let response;
    if (url.pathname.startsWith(PREFIX + "/")) {
      url.pathname = url.pathname.slice(PREFIX.length);
      response = await env.ASSETS.fetch(new Request(url, request));
    } else {
      response = await env.ASSETS.fetch(request);
    }
    const page = url.pathname === "/" || url.pathname === "/index.html";
    if (page && url.searchParams.get("map") === "bc" && response.ok) response = bcPage(response);
    if (url.hostname.endsWith(".workers.dev")) response = noindex(response);
    return response;
  },
};
