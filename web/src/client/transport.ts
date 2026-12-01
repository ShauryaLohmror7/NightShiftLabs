export class ApiError extends Error {
  constructor(public readonly status: number, message: string, public readonly body?: unknown) {
    super(message)
    this.name = "ApiError"
  }
}

export type Decoder<T> = (body: unknown) => T

export async function request<T>(
  path: string, decode: Decoder<T>, options: { method?: "GET" | "POST"; body?: unknown; signal?: AbortSignal; headers?: HeadersInit } = {},
): Promise<T> {
  if (!path.startsWith("/api/") || new URL(path, "http://localhost").pathname !== path.split("?")[0]) {
    throw new Error("Expected a same-origin API path")
  }
  const headers = new Headers(options.headers)
  headers.set("Accept", "application/json")
  if (options.body !== undefined) headers.set("Content-Type", "application/json")
  const response = await fetch(path, {
    method: options.method ?? "GET", signal: options.signal, headers, cache: "no-store",
    credentials: "same-origin", redirect: "error", body: JSON.stringify(options.body),
  })
  const json = response.headers.get("content-type")?.includes("json")
  const body: unknown = json ? await response.json() : undefined
  if (!response.ok) {
    throw new ApiError(response.status, `Request failed (HTTP ${response.status})`, body)
  }
  if (!json) throw new ApiError(response.status, "The service returned an unexpected response")
  return decode(body)
}
