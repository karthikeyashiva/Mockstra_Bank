function jsonError(status, code, message) {
  return new Response(
    JSON.stringify({
      success: false,
      error: { code, message },
    }),
    {
      status,
      headers: {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store",
      },
    }
  );
}

export async function onRequest(context) {
  const { request, env } = context;

  // Configured privately in Cloudflare Pages environment variables.
  const rawOrigin = env.BACKEND_TUNNEL_ORIGIN;

  if (!rawOrigin) {
    return jsonError(
      503,
      "BACKEND_NOT_CONFIGURED",
      "Mockstra Bank backend is not configured."
    );
  }

  let backendOrigin;

  try {
    backendOrigin = new URL(rawOrigin);

    if (
      backendOrigin.protocol !== "https:" ||
      backendOrigin.username ||
      backendOrigin.password ||
      (backendOrigin.pathname !== "/" && backendOrigin.pathname !== "") ||
      backendOrigin.search ||
      backendOrigin.hash
    ) {
      throw new Error("Invalid backend origin");
    }
  } catch {
    return jsonError(
      500,
      "INVALID_BACKEND_CONFIGURATION",
      "Backend proxy configuration is invalid."
    );
  }

  const incomingUrl = new URL(request.url);

  if (
    incomingUrl.pathname !== "/api" &&
    !incomingUrl.pathname.startsWith("/api/")
  ) {
    return jsonError(404, "NOT_FOUND", "API route not found.");
  }

  const targetUrl = new URL(
    incomingUrl.pathname + incomingUrl.search,
    backendOrigin.origin + "/"
  );

  const headers = new Headers(request.headers);

  // Remove headers that must not be forwarded as client-controlled values.
  const headersToRemove = [
    "host",
    "content-length",
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "x-real-ip",
    "forwarded",
  ];

  for (const name of headersToRemove) {
    headers.delete(name);
  }

  // Use Cloudflare's client IP, not a caller-supplied forwarding header.
  const clientIp = request.headers.get("cf-connecting-ip");

  if (clientIp) {
    headers.set("x-forwarded-for", clientIp);
  } else {
    headers.delete("x-forwarded-for");
  }

  headers.set("x-forwarded-proto", "https");
  headers.set("x-forwarded-host", incomingUrl.host);
  headers.delete("cf-connecting-ip");

  try {
    const upstream = await fetch(targetUrl.toString(), {
      method: request.method,
      headers,
      body:
        request.method === "GET" || request.method === "HEAD"
          ? undefined
          : request.body,
      redirect: "manual",
    });

    const responseHeaders = new Headers(upstream.headers);

    // Prevent private banking API responses from being cached.
    responseHeaders.set("Cache-Control", "no-store");
    responseHeaders.set("Pragma", "no-cache");

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    });
  } catch {
    return jsonError(
      502,
      "BACKEND_UNAVAILABLE",
      "Mockstra Bank backend is temporarily unavailable."
    );
  }
}