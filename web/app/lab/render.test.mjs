// Exercise the built Next route with local request/response streams, without a listener.
import assert from "node:assert/strict"
import { Socket } from "node:net"
import { after, before, test } from "node:test"
import next from "next"
import mockRequest from "next/dist/server/lib/mock-request.js"

const app = next({ dev: false })
before(() => app.prepare())
after(() => app.close())

for (const url of ["/lab", "/lab?run=local-reference", "/lab?capture=local-capture&level=1", "/lab?capture=missing-level", "/lab?experiment=selected&level=1"]) {
  test(url + " delivers a complete station reference before hydration", async () => {
    const chunks = []
    const { req, res } = mockRequest.createRequestResponseMocks({
      url, headers: { host: "localhost" }, socket: new Socket(),
      resWriter(chunk) { chunks.push(Buffer.from(chunk)); return true },
    })
    await app.getRequestHandler()(req, res)
    const html = Buffer.concat(chunks).toString("utf8")
    assert.equal(res.statusCode, 200)
    assert.match(html, /<svg [^>]+role="img"/)
    assert.match(html, /<caption>Documented nest coordinates/)
    assert.equal((html.match(/<th scope="row">/g) ?? []).length, 9)
    assert.doesNotMatch(html, /<canvas/)
    assert.doesNotMatch(html, /Reduced motion is enabled/)
    if (url.includes("experiment=selected")) assert.match(html, /No run selected for experiment/)
    if (url.includes("missing-level")) assert.match(html, /Select one run, or a capture with its level/)
    if (url.includes("local-capture")) assert.match(html, /Loading capture/)
    if (url.includes("local-reference")) assert.match(html, /Run stream/)
  })
}
