// Native EventSource cannot set a header when opening a fresh connection after a gap.
export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params
  const cursor = request.headers.get("Last-Event-ID") ?? new URL(request.url).searchParams.get("after") ?? "0"
  if (!/^\d+$/.test(cursor) || !Number.isSafeInteger(Number(cursor)) || !id || id === "." || id === ".." || id.includes("/")) {
    return Response.json({ code: "invalid_cursor", message: "Invalid run identifier or sequence" }, { status: 422 })
  }
  const origin = process.env.NIGHTSHIFT_API_ORIGIN ?? "http://127.0.0.1:8100"
  try {
    const source = await fetch(new URL("/api/runs/" + encodeURIComponent(id) + "/events", origin), {
      headers: { Accept: "text/event-stream", "Last-Event-ID": cursor }, cache: "no-store",
      signal: request.signal, redirect: "error",
    })
    return new Response(source.body, { status: source.status, headers: {
      "Content-Type": source.headers.get("Content-Type") ?? "application/octet-stream",
      "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no",
    } })
  } catch {
    return Response.json({ code: "unavailable", message: "Event service unavailable" }, { status: 503 })
  }
}
