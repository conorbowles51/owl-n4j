#!/usr/bin/env node
// The field test on a tester's copies, as the jobs login (an ordinary user) over plain http (lx-realcase F).
//   node journeys/fieldtest-live.mjs --main <case id> --money <case id> --width 1440|390 --theme light|dark --out <file.json>
//       [--shots <dir>] [--only tour|objectives]
// The field-test assignment is supplied by answering the page's own guidance read (/api/guidance/me) in the browser,
// so nothing is written to the jobs login's settings. Both cases must say "(synthetic)" in their titles.
// Tour: each of the steps in steps.ts must find its control ("found") and the last must end with Done.
// Objectives: Guide, then "Field test: objectives and tour", then each objective's "Open the screen for ..." must
// reach that objective's screen, and the screen must draw without an error.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { chromium } from "playwright"
import { readLogin, signIn } from "./lib.mjs"

const arg = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`)
  return i > 0 ? process.argv[i + 1] : fallback
}
const MAIN = arg("main"), MONEY = arg("money"), WIDTH = Number(arg("width", "1440")), THEME = arg("theme", "light")
const OUT = arg("out"), SHOTS = arg("shots"), ONLY = arg("only", "")
if (!MAIN || !MONEY || !OUT) {
  console.error("usage: --main <id> --money <id> --width 1440|390 --theme light|dark --out <file.json>")
  process.exit(2)
}
const HEIGHT = WIDTH < 600 ? 844 : 900
const here = dirname(fileURLToPath(import.meta.url))
const src = (p) => readFileSync(join(here, "../src/features/guidance/field-test", p), "utf8")

// The objectives and steps, read from their source so the check follows the files the app is built from.
const OBJ = []
for (const level of src("objectives.ts").split(/\n  \{\n    name: /).slice(1)) {
  const kase = /case: "(main|money)"/.exec(level)[1]
  for (const m of level.matchAll(/id: "(\w+)", title: "((?:[^"\\]|\\.)*)", path: "([^"]*)"/g))
    OBJ.push({ id: m[1], title: m[2].replace(/\\"/g, '"'), path: m[3], case: kase })
}
const STEPS = [...src("steps.ts").matchAll(/id: "(\w+)", title: "[^"]*", case: (null|"main"|"money"), path: "([^"]*)", target: "([^"]*)"/g)]
  .map((m) => ({ id: m[1], case: m[2] === "null" ? null : m[2].slice(1, -1), path: m[3], target: m[4] }))
const CASES = { main: MAIN, money: MONEY }
const addressOf = (path, role) => (path.startsWith("/") ? path : `/cases/${CASES[role]}/${path}`)

const login = readLogin()
const browser = await chromium.launch()
const { context, page } = await signIn(browser, login)
await page.setViewportSize({ width: WIDTH, height: HEIGHT })
await context.addInitScript((theme) => localStorage.setItem("owl-theme", theme), THEME)
const api = async (path) => {
  const r = await page.request.get(`${login.url}${path}`)
  return r.ok() ? r.json() : null
}
for (const id of [MAIN, MONEY]) {
  const c = await api(`/api/cases/${id}`)
  if (!/\(synthetic\)/i.test(c?.title || "")) {
    console.error(`refused: ${id} is not a synthetic case`)
    process.exit(2)
  }
}
let tours = {}
const settings = () => ({ guidance: "on", source: "user", case_default: null, tips_off: [], tours, history_collapsed: false,
  seen: [], auto_day: null, assigned: { "field-test": { main: MAIN, money: MONEY } } })
await context.route(/\/api\/guidance\/me(\/|\?|$)/, (route) => route.fulfill({ json: settings() }))

const errors = []
page.on("pageerror", (e) => errors.push(String(e.message).slice(0, 200)))
const results = { at: new Date().toISOString(), width: WIDTH, theme: THEME, main: MAIN, money: MONEY, tour: [], objectives: [] }
const stamp = () => new Date().toISOString()
const shot = async (name) => {
  if (!SHOTS) return
  mkdirSync(SHOTS, { recursive: true })
  await page.screenshot({ path: join(SHOTS, `${WIDTH}-${THEME}-${name}.png`) }).catch(() => undefined)
}
const broken = async () => page.getByText(/Something went wrong|Page not found|could not be loaded/i).count().catch(() => 0)

if (ONLY !== "objectives") {
  tours = {}
  await page.goto(`${login.url}/cases`, { waitUntil: "domcontentloaded" })
  for (let i = 0; i < STEPS.length; i += 1) {
    const step = STEPS[i]
    const t0 = Date.now()
    const popup = page.locator(`[data-testid="tour-popup"][data-field-test-step="${step.id}"]`)
    let state = "no popup"
    try {
      await popup.waitFor({ timeout: 240000 })
      for (let k = 0; k < 240; k += 1) {
        state = (await popup.getAttribute("data-target-state")) || "?"
        if (state !== "waiting") break
        await page.waitForTimeout(1000)
      }
    } catch { /* recorded as no popup */ }
    const box = await popup.boundingBox().catch(() => null)
    const whole = !!box && box.x >= 0 && box.y >= 0 && box.x + box.width <= WIDTH + 1 && box.y + box.height <= HEIGHT + 1
    results.tour.push({ step: step.id, state, whole, ms: Date.now() - t0 })
    console.log(`${stamp()} tour ${i + 1}/${STEPS.length} ${step.id} ${state} whole=${whole} ${Date.now() - t0}ms`)
    if (state !== "found" || !whole) await shot(`tour-${step.id}`)
    const last = i === STEPS.length - 1
    await popup.getByRole("button", { name: last ? "Done" : "Next", exact: true }).click({ timeout: 30000 }).catch(() => undefined)
  }
  results.tour_ended = (await page.locator('[data-testid="tour-popup"]').count()) === 0
}

if (ONLY !== "tour") {
  tours = { "field-test": { state: "done" } }
  let at = `${login.url}/cases/${MAIN}`
  for (const o of OBJ) {
    const t0 = Date.now()
    const want = addressOf(o.path, o.case).split("?")[0]
    let reached = false, error = null
    try {
      // The Guide sits in a case's footer: open the list from the case the last objective left us in.
      if (!page.url().includes("/cases/")) await page.goto(at, { waitUntil: "domcontentloaded" })
      // A screen's own tour (Corroborate on the graph) opens over the footer at 390 and covers the Guide button: a
      // person skips it, and so does the check. Skipped tours are counted in the results.
      // It can open late on a slow screen, so look again whenever the Guide button cannot be pressed.
      const other = page.locator('[data-testid="tour-popup"]')
      for (let attempt = 1; ; attempt++) {
        if (await other.isVisible().catch(() => false)) {
          await other.getByRole("button", { name: "Skip tour", exact: true }).click({ timeout: 30000 })
          results.tours_skipped = (results.tours_skipped || 0) + 1
        }
        try {
          await page.locator('[data-guide="guide-menu"]').first().click({ timeout: attempt < 4 ? 30000 : 120000 })
          break
        } catch (e) {
          if (attempt >= 4) throw e
        }
      }
      await page.locator('[data-guide="guide-field-test"]').click({ timeout: 30000 })
      await page.getByRole("button", { name: `Open the screen for ${o.title}`, exact: true }).click({ timeout: 60000 })
      await page.waitForURL((u) => u.pathname === want, { timeout: 60000 })
      reached = true
      await page.waitForTimeout(4000)
      if (await broken()) error = "error shown"
      at = page.url().includes("/cases/") ? page.url() : at
    } catch (e) {
      error = String(e?.message ?? e).split("\n")[0].slice(0, 160)
    }
    results.objectives.push({ id: o.id, reached, error, ms: Date.now() - t0 })
    console.log(`${stamp()} objective ${o.id} reached=${reached} ${error || "ok"} ${Date.now() - t0}ms`)
    if (!reached || error) await shot(`objective-${o.id}`)
  }
}
results.page_errors = errors.slice(0, 20)
writeFileSync(OUT, JSON.stringify(results, null, 1))
const tourOk = results.tour.filter((s) => s.state === "found" && s.whole).length
const objOk = results.objectives.filter((o) => o.reached && !o.error).length
console.log(`${stamp()} ${WIDTH} ${THEME}: tour ${tourOk}/${results.tour.length} found and whole, ended ${results.tour_ended}; objectives ${objOk}/${results.objectives.length}`)
await browser.close()
