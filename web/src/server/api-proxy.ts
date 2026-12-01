const loopback = new Set(["127.0.0.1", "localhost", "[::1]"])
const cookieNamePattern = /^[A-Za-z0-9!#$%&'*+.^_`|~-]+$/
type Environment = { NIGHTSHIFT_API_ORIGIN?: string; NIGHTSHIFT_CONTROLLER_WEB_ORIGIN?: string; NIGHTSHIFT_CONTROLLER_SESSION_COOKIE?: string }
type ProxyOptions = { cursor?: string; environment?: Environment }

function problem(status: number, code: string, message: string) {
  return Response.json({code, message}, {status, headers:{"Cache-Control":"no-store"}})
}

function origin(value: string) {
  const url = new URL(value)
  if (!["http:","https:"].includes(url.protocol) || url.username || url.password || url.search || url.hash ||
      url.pathname !== "/") throw new Error("Invalid origin")
  return url
}

function configuration(env: Environment) {
  const upstream = origin(env.NIGHTSHIFT_API_ORIGIN ?? "http://127.0.0.1:8100")
  if (!loopback.has(upstream.hostname)) throw new Error("Upstream must be loopback")
  if (env.NIGHTSHIFT_CONTROLLER_WEB_ORIGIN === undefined && env.NIGHTSHIFT_CONTROLLER_SESSION_COOKIE === undefined) {
    return {upstream, controller:null}
  }
  const cookie = env.NIGHTSHIFT_CONTROLLER_SESSION_COOKIE ?? ""
  const web = origin(env.NIGHTSHIFT_CONTROLLER_WEB_ORIGIN ?? "")
  if (!cookieNamePattern.test(cookie) || (web.protocol !== "https:" && !loopback.has(web.hostname))) {
    throw new Error("Invalid controller proxy configuration")
  }
  return {upstream, controller:{web, cookie}}
}

function sessionCookie(headers: Headers, name: string) {
  const prefix = name + "="
  const matching = (headers.get("Cookie") ?? "").split(";").map(v=>v.trim()).filter(v=>v.startsWith(prefix))
  if (matching.length !== 1) return null
  const value = matching[0].slice(prefix.length)
  return /^[\x21\x23-\x2b\x2d-\x3a\x3c-\x5b\x5d-\x7e]+$/.test(value) ? prefix + value : null
}

export async function forwardApi(request: Request, parts: readonly string[], options: ProxyOptions = {}) {
  let config
  try { config = configuration(options.environment ?? process.env as Environment) }
  catch { return problem(503,"unavailable","The API proxy configuration is unavailable.") }
  if (!parts.length || parts.some(p=>!p || p==="." || p===".." || /[\/\\]/.test(p) || Array.from(p).some(c => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127))) {
    return problem(422,"invalid_path","Invalid API resource path.")
  }
  const url = new URL(request.url)
  const target = new URL("/api/" + parts.map(encodeURIComponent).join("/"), config.upstream)
  if (options.cursor === undefined) target.search = url.search
  const headers = new Headers()
  for (const name of ["Accept","Content-Type","Idempotency-Key","Origin","Sec-Fetch-Site"]) {
    const value = request.headers.get(name)
    if (value !== null) headers.set(name,value)
  }
  if (!config.controller) {
    const host = request.headers.get("Host") ?? url.host
    try {
      const local = origin("http://" + host)
      const browser = request.headers.get("Origin")
      if (!loopback.has(local.hostname) || (browser && origin(browser).host !== local.host) ||
          request.headers.get("Sec-Fetch-Site") === "cross-site") {
        return problem(403,"unauthorized","This preview serves the local workbench.")
      }
    } catch { return problem(403,"unauthorized","This preview serves the local workbench.") }
  }
  if (config.controller) {
    const {web, cookie} = config.controller
    const host = request.headers.get("Host") ?? url.host
    const browserOrigin = request.headers.get("Origin")
    const site = request.headers.get("Sec-Fetch-Site")
    const write = !["GET","HEAD"].includes(request.method)
    if (host.toLowerCase() !== web.host || (browserOrigin !== null && browserOrigin !== web.origin) ||
        (write && browserOrigin !== web.origin) || (site && site !== "same-origin" && site !== "none")) {
      return problem(403,"unauthorized","A same-origin controller session is required.")
    }
    const value = sessionCookie(request.headers,cookie)
    if (!value) return problem(401,"unauthorized","Sign in through the controller host.")
    headers.set("Cookie",value)
    // The browser origin was checked above. The ASGI workbench accepts its loopback origin.
    if (browserOrigin !== null) headers.set("Origin",config.upstream.origin)
  }
  if (options.cursor !== undefined) {
    headers.set("Accept","text/event-stream")
    headers.set("Last-Event-ID",options.cursor)
  }
  try {
    const init: RequestInit & {duplex?: "half"} = {
      method:request.method, headers, signal:request.signal, cache:"no-store", redirect:"error",
    }
    if (request.body !== null && request.method !== "GET" && request.method !== "HEAD") {
      init.body = request.body
      init.duplex = "half"
    }
    const result = await fetch(target,init)
    const out = new Headers({"Cache-Control": options.cursor === undefined ? "no-store" : "no-store, no-transform"})
    for (const name of ["Content-Type","Content-Disposition","X-Nightshift-Source","Allow"]) {
      const value = result.headers.get(name)
      if (value !== null) out.set(name,value)
    }
    if (options.cursor !== undefined) out.set("X-Accel-Buffering","no")
    return new Response(result.body,{status:result.status,headers:out})
  } catch { return problem(503,"unavailable","The upstream API is unavailable.") }
}
