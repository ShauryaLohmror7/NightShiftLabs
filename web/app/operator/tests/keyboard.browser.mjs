import test from "node:test"
import { chromium, expect } from "@playwright/test"

test("answer and hold a local fixture using the keyboard", async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    await page.goto(new URL("/operator", process.env.NIGHTSHIFT_WEB_ORIGIN ?? "http://127.0.0.1:3100").href)
    await page.getByLabel("Example form").focus()
    await page.keyboard.press("Tab")
    await expect(page.getByRole("textbox", { name: "Plate barcode", exact: true })).toBeFocused()
    await page.keyboard.type("0007")
    await page.keyboard.press("Tab")
    await page.keyboard.type("MK")
    await page.keyboard.press("Tab")
    await page.keyboard.press("c")
    await page.keyboard.press("Tab")
    await page.keyboard.press("n")
    await expect(page.getByRole("combobox", { name: "Is the lid off?", exact: true })).toHaveValue("false")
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
