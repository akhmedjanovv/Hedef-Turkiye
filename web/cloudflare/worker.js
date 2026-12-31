// The accounting platform's address on Cloudflare (https://hisob.<account>.workers.dev).
// Every request is passed on to the platform's server (ORIGIN, written in when the server uploads
// this Worker), and the answer comes back as it is. The data stays in one place, next to the bot.
//
// Forms sent from this address are vouched for: their Origin header becomes the server's own, so the
// server's «only from our own pages» check accepts them. Forms from any other site keep their Origin
// and are refused as before.

const HOP_HEADERS = ["host", "connection", "keep-alive", "transfer-encoding", "upgrade", "content-length", "expect"];

export default {
  async fetch(request, env) {
    const origin = new URL(env.ORIGIN);
    const url = new URL(request.url);
    const target = new URL(url.pathname + url.search, origin);

    const headers = new Headers(request.headers);
    for (const name of HOP_HEADERS) {
      headers.delete(name);
    }
    if (headers.get("Origin") === url.origin) {
      headers.set("Origin", origin.origin);
    }
    headers.set("X-Forwarded-Host", url.host);
    headers.set("X-Forwarded-Proto", url.protocol.slice(0, -1));

    const init = { method: request.method, headers, redirect: "manual" };
    if (request.method !== "GET" && request.method !== "HEAD") {
      init.body = await request.arrayBuffer();
    }
    let response;
    try {
      response = await fetch(target.toString(), init);
    } catch (error) {
      return new Response("The server is not answering. Please try again in a minute.", {
        status: 502,
        headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
      });
    }

    // A redirect to the server's own address comes back pointing at this address.
    const location = response.headers.get("Location");
    if (!location) {
      return response;
    }
    const moved = new URL(location, target);
    if (moved.host !== origin.host) {
      return response;
    }
    const answer = new Response(response.body, response);
    answer.headers.set("Location", new URL(moved.pathname + moved.search + moved.hash, url.origin).toString());
    return answer;
  },
};
