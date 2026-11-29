// Serves the static site in web/ under the /canciv/ path (https://j3ai.dev/canciv/). The site uses relative URLs,
// so it only needs the trailing slash: /canciv redirects to /canciv/, and /canciv/x is served from the asset x.
// www.j3ai.dev redirects to the same path on j3ai.dev, and the j3ai.dev root redirects to /canciv/. Other requests
// (the workers.dev root) are served as is.
const PREFIX = "/canciv";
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
    if (url.pathname.startsWith(PREFIX + "/")) {
      url.pathname = url.pathname.slice(PREFIX.length);
      return env.ASSETS.fetch(new Request(url, request));
    }
    return env.ASSETS.fetch(request);
  },
};
