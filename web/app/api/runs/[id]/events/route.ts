import { forwardApi } from "../../../../../src/server/api-proxy"

// Native EventSource uses Last-Event-ID on reconnect and a query cursor for a fresh subscription.
export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params
  const cursor = request.headers.get("Last-Event-ID") ?? new URL(request.url).searchParams.get("after") ?? "0"
  if (!/^\d+$/.test(cursor) || !Number.isSafeInteger(Number(cursor)) || !id || id === "." || id === ".." || id.includes("/")) {
    return Response.json({ code:"invalid_cursor", message:"Invalid run identifier or sequence" }, {status:422})
  }
  return forwardApi(request,["runs",id,"events"],{cursor})
}
