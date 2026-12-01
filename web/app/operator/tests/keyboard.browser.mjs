import test from "node:test"
import { chromium, expect } from "@playwright/test"

test("answer and hold a local fixture using the keyboard", async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    await page.goto("http://127.0.0.1:3211/operator")
    await page.getByLabel("Example form").focus()
    await page.keyboard.press("Tab")
    await expect(page.getByLabel("Plate barcode")).toBeFocused()
    await page.keyboard.type("0007")
    await page.keyboard.press("Tab")
    await page.keyboard.type("MK")
    await page.keyboard.press("Tab")
    await page.keyboard.press("End")
    await page.keyboard.press("Tab")
    await page.keyboard.press("End")
    await expect(page.getByLabel("Is the lid off?")).toHaveValue("false")
    await page.keyboard.press("Tab")
    await expect(page.getByRole("button", { name: "Check fixture response" })).toBeFocused()
    await page.keyboard.press("Tab")
    await page.keyboard.press("Enter")
    await expect(page.getByRole("button", { name: "Return to prompt" })).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(page.getByRole("button", { name: "Hold response and escalate" })).toBeFocused()
    await page.keyboard.press("Shift+Tab")
    await page.keyboard.press("Enter")
    await expect(page.getByText("Fixture response validated locally.")).toBeVisible()
  } finally {
    await browser.close()
  }
})
