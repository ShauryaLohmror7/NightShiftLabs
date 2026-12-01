import assert from "node:assert/strict"
import test from "node:test"
import { forwardApi } from "../server/api-proxy"

const options = {environment:{NIGHTSHIFT_API_ORIGIN:"http://127.0.0.1:8215",
  NIGHTSHIFT_CONTROLLER_WEB_ORIGIN:"https://control.example.test",
  NIGHTSHIFT_CONTROLLER_SESSION_COOKIE:"__Host-workbench"}}
const incoming = {
  Cookie:"unrelated=example; __Host-workbench=test-session", Authorization:"Bearer example",
  "X-Nightshift-Controller":"true","X-Forwarded-User":"untrusted","X-Forwarded-Host":"elsewhere.example",
  "Sec-Fetch-Site":"same-origin","Idempotency-Key":"mock-request",Origin:"https://control.example.test",
}
test("preview strips credentials and asserted identities for ordinary API and SSE", async t => {
  const calls: Headers[] = []
  t.mock.method(globalThis,"fetch",async (target: URL, init: RequestInit)=>{
    assert.equal(target.origin,"http://127.0.0.1:8100")
    calls.push(new Headers(init.headers))
    return new Response("record",{headers:{"Set-Cookie":"unrelated=test","X-Forwarded-User":"a"}})
  })
  for (const cursor of [undefined,"7"]) {
    const r=await forwardApi(new Request("http://localhost:3100/api/test", {headers:{...incoming,Origin:"http://localhost:3100"}}), ["test"], {environment:{},cursor})
    assert.equal(r.status,200)
    assert.equal(r.headers.get("set-cookie"),null)
    assert.equal(r.headers.get("x-forwarded-user"),null)
  }
  for(const headers of calls) for(const key of ["cookie","authorization","x-forwarded-user","x-forwarded-host","x-nightshift-controller"]) {
    assert.equal(headers.has(key),false)
  }
  assert.equal(calls[1].get("Last-Event-ID"),"7")
})

test("configured workbench relays one named cookie on HTTP and EventSource without promoting identity",async t=>{
  const fetch=t.mock.method(globalThis,"fetch",async (url:URL, init: RequestInit)=>{
    assert.equal(url.origin,"http://127.0.0.1:8215")
    assert.equal(init.redirect,"error")
    const headers=new Headers(init.headers)
    assert.equal(headers.get("cookie"),"__Host-workbench=test-session")
    assert.equal(headers.get("origin"),url.origin)
    for(const key of ["authorization","x-nightshift-controller","x-forwarded-user","x-forwarded-host"]) assert.equal(headers.has(key),false)
    if(init.method==="POST") {
      assert.equal(headers.get("idempotency-key"),"mock-request")
      assert.equal(await new Response(init.body).text(),'{"value":false}')
      assert.equal(url.pathname,"/api/experiments/x/execute")
    } else assert.equal(headers.get("Last-Event-ID"),"3")
    return new Response("accepted")
  })
  const post=new Request("https://control.example.test/api/experiments/x/execute",{method:"POST",headers:incoming,body:'{"value":false}'})
  assert.equal((await forwardApi(post,["experiments","x","execute"],options)).status,200)
  const stream=await forwardApi(new Request("https://control.example.test/api/runs/r/events",{headers:incoming}),["runs","r","events"],{...options,cursor:"3"})
  assert.equal(stream.headers.get("X-Accel-Buffering"),"no")
  assert.equal(stream.headers.get("Cache-Control"),"no-store, no-transform")
  assert.equal(fetch.mock.callCount(),2)
})

test("bad deployment, foreign origin, spoofed host, duplicate/missing session and cross-site writes fail before upstream",async t=>{
  const fetch=t.mock.method(globalThis,"fetch",async()=>new Response("unexpected"))
  const req=(overrides:Record<string,string>)=>new Request("https://control.example.test/api/runs",{headers:{...incoming,...overrides},method:"POST"})
  const rejected: Record<string,string>[] = [{Origin:"https://foreign.example"},{"Sec-Fetch-Site":"same-site"},{Host:"foreign.example"},
    {Cookie:"other=x"},{Cookie:"__Host-workbench=a; __Host-workbench=b"}]
  for(const overrides of rejected) {
    const response=await forwardApi(req(overrides),["runs"],options)
    assert.ok([401,403].includes(response.status))
  }
  const noOrigin=req({});noOrigin.headers.delete("Origin")
  assert.equal((await forwardApi(noOrigin,["runs"],options)).status,403)
  for(const env of [{NIGHTSHIFT_API_ORIGIN:"https://foreign.example"},{NIGHTSHIFT_API_ORIGIN:"http://localhost:8100/mapped"},
    {NIGHTSHIFT_CONTROLLER_WEB_ORIGIN:"https://control.example.test"},{NIGHTSHIFT_CONTROLLER_SESSION_COOKIE:"session"}]) {
    assert.equal((await forwardApi(req({}),["runs"],{environment:env})).status,503)
  }
  for(const path of [["..","device"],["x/y"],["x\\y"]]) assert.equal((await forwardApi(req({}),path,options)).status,422)
  assert.equal(fetch.mock.callCount(),0)
})
