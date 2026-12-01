// Bind both servers to loopback. Browser requests use a same-origin path.
const backend = new URL(process.env.NIGHTSHIFT_API_ORIGIN ?? "http://127.0.0.1:8100")
if (!["localhost", "127.0.0.1", "[::1]"].includes(backend.hostname) ||
    !["http:", "https:"].includes(backend.protocol) || backend.username || backend.password ||
    backend.pathname !== "/" || backend.search || backend.hash) {
  throw new Error("NIGHTSHIFT_API_ORIGIN must be a loopback HTTP origin")
}

/** @type {import('next').NextConfig} */
const config = {
  devIndicators: false,
  async rewrites() {
    return { fallback: [{ source: "/api/:path*", destination: backend.origin + "/api/:path*" }] }
  },
}
export default config
