const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json" },
  });

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

const CANONICAL = "saturly.run";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    // shield domains (.com/.uk) and www → canonical host, path preserved
    if (url.hostname !== CANONICAL) {
      url.hostname = CANONICAL;
      return Response.redirect(url.toString(), 301);
    }

    // Mobile invitations keep the organizer key in the fragment, on the phone.
    if (url.pathname === "/j" || url.pathname === "/j/") {
      if (!["GET", "HEAD"].includes(request.method)) {
        return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
      }
      const assetUrl = new URL("/j/", url.origin);
      const asset = await env.ASSETS.fetch(new Request(assetUrl, { method: request.method }));
      const response = new Response(asset.body, asset);
      response.headers.set("Referrer-Policy", "no-referrer");
      response.headers.set("X-Robots-Tag", "noindex, nofollow");
      response.headers.set("X-Content-Type-Options", "nosniff");
      response.headers.set("Cache-Control", "no-store");
      return response;
    }

    if (url.pathname === "/api/subscribe") {
      if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405);
      let body;
      try {
        body = await request.json();
      } catch {
        return json({ error: "bad_request" }, 400);
      }
      // honeypot: bots fill the hidden field — pretend success, store nothing
      if (body.website) return json({ ok: true });

      const email = String(body.email || "").trim().toLowerCase();
      if (!EMAIL_RE.test(email) || email.length > 254) return json({ error: "invalid_email" }, 400);

      const country = request.cf?.country || null;
      await env.DB.prepare(
        "INSERT INTO subscribers (email, created_at, country) VALUES (?1, datetime('now'), ?2) " +
          "ON CONFLICT(email) DO NOTHING"
      )
        .bind(email, country)
        .run();
      return json({ ok: true });
    }

    return env.ASSETS.fetch(request);
  },
};
