// Run against the local production build. Any run/capture responses below are local fixtures.
import assert from "node:assert/strict"
import { after, before, test } from "node:test"
import { chromium } from "@playwright/test"

const url = process.env.NIGHTSHIFT_LAB_URL ?? "http://127.0.0.1:3109/lab"
let browser
before(async () => { browser = await chromium.launch() })
after(async () => { await browser?.close() })

test("reduced motion and a mobile viewport retain the full station reference", async () => {
  const page = await browser.newPage({ reducedMotion: "reduce", viewport: { width: 390, height: 844 } })
  try {
    await page.goto(url)
    await page.getByText("Reduced motion is enabled.", { exact: false }).waitFor()
    assert.equal(await page.getByRole("button", { name: "3D" }).isDisabled(), true)
    assert.equal(await page.locator("canvas").count(), 0)
    assert.equal(await page.locator("tbody tr").count(), 9)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  } finally { await page.close() }
})

test("WebGL initialization failure restores the labelled 2D view", async () => {
  const page = await browser.newPage()
  try {
    await page.addInitScript(() => {
      const get = HTMLCanvasElement.prototype.getContext
      HTMLCanvasElement.prototype.getContext = function(type, ...parameters) {
        return type.includes("webgl") ? null : get.call(this, type, ...parameters)
      }
    })
    await page.goto(url)
    await page.getByText("3D rendering is unavailable.", { exact: false }).waitFor()
    await page.getByRole("img", { name: "Workcell schematic seen from the PF400 rail" }).waitFor()
    assert.equal(await page.getByRole("button", { name: "2D" }).getAttribute("aria-pressed"), "true")
  } finally { await page.close() }
})

test("projector view renders on demand, tracks orbit frame times and recovers from context loss", async t => {
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } })
  try {
    await page.addInitScript(() => {
      window.benchFrames = []
      const clear = WebGL2RenderingContext.prototype.clear
      WebGL2RenderingContext.prototype.clear = function(mask) {
        if (mask & this.COLOR_BUFFER_BIT) window.benchFrames.push(performance.now())
        return clear.call(this, mask)
      }
    })
    await page.goto(url)
    await page.getByText("Drag the 3D bench to rotate the view.").waitFor()
    await page.waitForFunction(() => window.benchFrames.length > 0)
    const canvas = page.locator("canvas")
    const bounds = await canvas.boundingBox()
    assert.ok(bounds)
    const x = bounds.x + bounds.width / 2, y = bounds.y + bounds.height / 2
    await page.mouse.move(x, y)
    await page.evaluate(() => {
      document.addEventListener("pointerdown", e => { window.benchPointer = e.pointerId }, { once: true })
    })
    await page.mouse.down()
    // Drive the captured pointer at display cadence so runner I/O is outside the timing sample.
    await canvas.evaluate(async (el, { x, y }) => {
      window.benchFrames.length = 0
      for (let i = 0; i < 80; i++) {
        await new Promise(resolve => requestAnimationFrame(resolve))
        el.dispatchEvent(new PointerEvent("pointermove", {
          bubbles: true, pointerId: window.benchPointer, pointerType: "mouse", buttons: 1,
          clientX: x + 2 * Math.abs(i % 20 - 10), clientY: y,
        }))
      }
    }, { x, y })
    await page.mouse.up()
    const samples = await page.evaluate(() => window.benchFrames.slice(3))
    assert.ok(samples.length >= 30, "Orbit must produce enough rendered frames for a timing sample")
    const gaps = samples.slice(1).map((value, i) => value - samples[i]).sort((a, b) => a - b)
    const p95 = gaps[Math.ceil(gaps.length * 0.95) - 1]
    t.diagnostic(`Orbit: ${gaps.length} frame intervals, p95 ${p95.toFixed(1)} ms`)
    // Allow one millisecond of timing jitter around a 30 fps interaction budget.
    assert.ok(p95 <= 1000 / 30 + 1, "Orbit p95 frame interval exceeds the projector budget")

    await page.waitForTimeout(300)
    const idle = await page.evaluate(() => window.benchFrames.length)
    await page.waitForTimeout(350)
    assert.equal(await page.evaluate(() => window.benchFrames.length), idle)

    await canvas.evaluate(el => el.getContext("webgl2").getExtension("WEBGL_lose_context").loseContext())
    await page.getByText("3D rendering is unavailable.", { exact: false }).waitFor()
    assert.equal(await canvas.count(), 0)
  } finally { await page.close() }
})

test("keyboard users can inspect a station and scrub the local SDK rehearsal in reduced motion", async () => {
  const page = await browser.newPage({ reducedMotion: "reduce" })
  try {
    await page.goto(url)
    await page.getByLabel("Inspect station").selectOption("vspin")
    await page.getByText("The arm serves the Access2 stage.", { exact: false }).waitFor()
    await page.getByText("Recording tools", { exact: true }).click()
    await page.getByRole("button", { name: "Replay local SDK rehearsal" }).click()
    await page.getByText(/Replay · Local mock · local-sdk-/).waitFor()
    const slider = page.getByRole("slider", { name: "Recording event" })
    await slider.focus()
    await slider.press("ArrowRight")
    assert.equal(await slider.inputValue(), "1")
    assert.equal(await page.locator("canvas").count(), 0)
  } finally { await page.close() }
})
