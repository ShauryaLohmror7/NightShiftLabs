import { forwardApi } from "../../../src/server/api-proxy"

export const dynamic = "force-dynamic"
type Context = { params: Promise<{ path: string[] }> }
async function route(request: Request, context: Context) {
  return forwardApi(request,(await context.params).path)
}
export { route as GET, route as HEAD, route as POST }
