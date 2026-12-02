// lx-phonechrono live walk: Show on Timeline -> the phone's day -> two items on the case timeline -> removed again.
// Writes only in the synthetic Phones-only check case (owned by the jobs login); the real case is read by counts only.
import { chromium } from "playwright"
import { readLogin, signIn } from "./lib.mjs"

const CASE = "4aa79795-1076-4c75-985f-784936abb71f"
const PHONE = "7a7fd30e-6778-424c-8f88-499505a67a33"
const REAL = process.env.REAL_CASE
const REAL_PHONE = process.env.REAL_PHONE
const out = "/mnt/owl-data/fin-wt/headless/userfb/lx-phonechrono/shots"
const login = readLogin()
const browser = await chromium.launch()
const { context, page } = await signIn(browser, login)
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a)
let clicks = 0
const click = async (loc) => { clicks += 1; await loc.click() }
const shot = async (name) => { await page.screenshot({ path: `${out}/${name}.png` }); log("shot", name) }
const api = async (path) => {
  const t = Date.now()
  const r = await page.request.get(`${login.url}${path}`)
  return { status: r.status(), ms: Date.now() - t, body: r.ok() ? await r.json() : await r.text() }
}

try {
  log("secure", await page.evaluate(() => window.isSecureContext))
  // 1. from a record: the conversations screen, first message, its panel's Show on Timeline
  await page.goto(`${login.url}/cases/${CASE}/phones/${PHONE}/records/conversations`, { waitUntil: "domcontentloaded" })
  const row = page.getByRole("button", { name: "Open the record behind this" }).first()
  let fromRecord = false
  try {
    await row.waitFor({ state: "attached", timeout: 90000 })
    clicks += 1
    await row.click({ force: true })
    const btn = page.getByRole("button", { name: "Show on Timeline" }).first()
    await btn.waitFor({ timeout: 30000 })
    await click(btn)
    await page.waitForURL(/\/day\?record=/, { timeout: 30000 })
    fromRecord = true
    log("show-on-timeline ->", page.url().replace(login.url, ""), "clicks", clicks)
  } catch (e) {
    log("record route failed, opening the day directly:", String(e.message).split("\n")[0])
    await page.goto(`${login.url}/cases/${CASE}/phones/${PHONE}/day`, { waitUntil: "domcontentloaded" })
  }
  await page.getByRole("heading", { name: "Day by day" }).waitFor({ timeout: 60000 })
  await page.locator("section[aria-label=\"The day's records\"] h2").waitFor({ timeout: 90000 })
  log("day heading", await page.locator("section[aria-label=\"The day's records\"] h2").innerText())
  log("zone sentence", (await page.getByText(/Times are /).first().innerText()).slice(0, 120))
  const marked = await page.locator("li.bg-amber-500\\/15, li[class*='bg-amber']").count()
  log("from record:", fromRecord, "highlighted rows", marked)
  const rows = await page.locator("li[data-record]").count()
  log("rows shown", rows, "kind chips", await page.locator("fieldset[aria-label='Kinds of record'] label").allInnerTexts())
  await shot("after-day-1440")

  // 2. two items onto the case timeline
  const boxes = page.locator("li[data-record] input[type=checkbox]:not([disabled])")
  const before = clicks
  await click(boxes.nth(0))
  await click(boxes.nth(1))
  await click(page.getByRole("button", { name: "Add to case timeline" }))
  const status = page.getByRole("status").filter({ hasText: /case timeline/ })
  await status.waitFor({ timeout: 60000 })
  log("added:", await status.innerText(), "clicks for two items", clicks - before)
  await page.getByText("On the case timeline").first().waitFor({ timeout: 30000 })
  log("rows marked on case timeline", await page.getByText("On the case timeline").count())
  await shot("after-day-added-1440")

  // 3. the case timeline shows them as from the phone; remove one there in one click
  await page.goto(`${login.url}/cases/${CASE}/timeline`, { waitUntil: "domcontentloaded" })
  const from = page.locator("[data-phone-source]")
  await from.first().waitFor({ timeout: 120000 })
  log("case timeline phone entries", await from.count(), (await from.first().innerText()).replace(/\s+/g, " "))
  await from.first().scrollIntoViewIfNeeded()
  await shot("after-case-timeline-1440")
  const n0 = await from.count()
  const c0 = clicks
  await click(from.first().getByRole("button", { name: "Remove from case timeline" }))
  await page.waitForFunction((n) => document.querySelectorAll("[data-phone-source]").length === n - 1, n0, { timeout: 60000 })
  log("removed on the case timeline in", clicks - c0, "click; left", await from.count())

  // 4. the other one from the phone's day
  await page.goto(`${login.url}/cases/${CASE}/phones/${PHONE}/day`, { waitUntil: "domcontentloaded" })
  const rm = page.getByRole("button", { name: "Remove" })
  await rm.first().waitFor({ timeout: 90000 })
  await click(rm.first())
  await page.getByText(/Taken off the case timeline/).waitFor({ timeout: 60000 })
  log("removed from the day page; still marked", await page.getByText("On the case timeline").count())

  // 5. widths and themes of the day page
  for (const [w, h] of [[1440, 900], [390, 844]]) {
    for (const scheme of ["light", "dark"]) {
      await page.evaluate((s) => localStorage.setItem("owl-theme", s), scheme)
      await page.setViewportSize({ width: w, height: h })
      await page.goto(`${login.url}/cases/${CASE}/phones/${PHONE}/day`, { waitUntil: "domcontentloaded" })
      await page.locator("section[aria-label=\"The day's records\"] h2").waitFor({ timeout: 90000 })
      await page.waitForTimeout(4000)
      const over = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
      log("viewport", w, scheme, "horizontal overflow", over)
      await shot(`after-day-${w}-${scheme}`)
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })

  // 6. the real case, read only, counts and timings
  if (REAL && REAL_PHONE) {
    const d = await api(`/api/phones/chronology/days?case_id=${REAL}&phones=${REAL_PHONE}`)
    log("real days", d.status, d.ms, "ms", d.body.days?.length, "days", d.body.total, "records", d.body.zone?.name)
    const busiest = [...(d.body.days ?? [])].sort((a, b) => b.count - a.count)[0]
    const one = await api(`/api/phones/chronology/day?case_id=${REAL}&phones=${REAL_PHONE}&day=${busiest.day}`)
    log("real busiest day", busiest.count, "->", one.status, one.ms, "ms", one.body.total)
  }
} catch (e) {
  log("FAILED", String(e.message).split("\n")[0])
  await shot("failure")
  process.exitCode = 1
} finally {
  await context.close()
  await browser.close()
}
