// The money case's answers, read through the app as a signed-in person on the plain-http site.
//
//   LX_DEMO_CASE=<money case or a copy> node journeys/live-money-key.mjs --out <file.json>
//
// Each check names the field-test objective whose answer it reads (a24, a25, a26) or the fact the tester pages state.
// The expected values are measured on the realistic money build (moneycase.py, 18 Dec 2026), and a check reads the
// app's own Follow-the-money leads: nothing here is tuned to pass. Read-only.
import { writeFileSync } from "node:fs"
import { chromium } from "playwright"
import { CASES, readLogin, signIn } from "./lib.mjs"

const arg = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`)
  return i > 0 ? process.argv[i + 1] : fallback
}
const out = arg("out")
if (!out) {
  console.error("usage: --out <file.json>")
  process.exit(2)
}
const C = process.env.LX_DEMO_CASE || CASES.money

const login = readLogin()
const browser = await chromium.launch()
const { context } = await signIn(browser, login)
const page = await context.newPage()
await page.goto(`${login.url}/cases/${C}`, { waitUntil: "domcontentloaded" })
if ((await page.evaluate(() => window.isSecureContext)) !== false) throw new Error("isSecureContext was not false")
const get = async (p) => page.evaluate(async (path) => {
  const r = await fetch(path, { credentials: "include" })
  return { status: r.status, body: await r.json().catch(() => null) }
}, p)
const title = String((await get(`/api/cases/${C}`)).body?.title || "")
if (!/synthetic/i.test(title)) throw new Error("refused: the case title does not say synthetic")

const results = []
const found = (id, ok, detail) => {
  results.push({ id, result: ok ? "found" : "missed", detail })
  console.log(`${id.padEnd(5)} ${(ok ? "found" : "missed").padEnd(6)} ${detail}`)
}
const usd = (minor) => (Number(minor) / 100).toFixed(2)

const matters = (await get(`/api/financial/matters?case_id=${C}`)).body?.matters || []
if (!matters.length) throw new Error("no matter on this case: the brief is entered by money_seed.py")
const r = (await get(`/api/financial/matters/${matters[0].id}/leads?case_id=${C}`)).body || {}
const leads = r.leads || []
const one = (kind, re) => leads.filter((l) => l.kind === kind && re.test(l.title || ""))
const sum = (ls) => ls.reduce((n, l) => n + Number(l.amount_minor || 0), 0)

// a24: what reached Dale directly, from the date of the power of attorney and before it
const from = one("reaching_direct", /Direct, from 14 Mar 2025/), before = one("reaching_direct", /Direct, before 14 Mar 2025/)
found("a24", sum(from) === 2760000 && /^19 payments/.test(from[0]?.explanation || "") && sum(before) === 60000 && /^2 payments/.test(before[0]?.explanation || ""),
  `Direct from the date ${usd(sum(from))} (${(from[0]?.explanation || "").split(" left")[0]}), before it ${usd(sum(before))} (${(before[0]?.explanation || "").split(" left")[0]}); key 27,600.00 in 19 and 600.00 in 2`)

// a25: the 40,000 into the joint account is not counted as reaching him directly; the joint account is its own lead
const joint = one("reaching_joint", /several names/)
found("a25", leads.filter((l) => /^reaching_/.test(l.kind)).every((l) => Number(l.amount_minor) !== 4000000) && joint.length > 0,
  `no lead counts the 40,000.00 as reaching him; out of the joint account: ${joint.map((l) => usd(l.amount_minor)).join(", ") || "none"}`)

// a26: cash after Edith moved into care
const cash = one("cash_after_event", /moved into care/)
found("a26", sum(cash) === 1080000 && /28 withdrawals/.test(cash[0]?.explanation || ""), `cash after the move into care ${usd(sum(cash))}: ${(cash[0]?.explanation || "").split(": ").pop()}; key 10,800.00 in 28`)

// the coverage line and the paid-for leads, as FACTS-CHANGED.md states them
const cov = r.coverage || {}
found("cover", cov.points_at_minor === 5527500 && cov.left_minor === 18672326, `brief points at ${usd(cov.points_at_minor)} of ${usd(cov.left_minor)}; key 55,275.00 of 186,723.26`)
const paid = leads.filter((l) => l.check_label === "Payments from the owner that paid for the trusted person")
found("paid", sum(paid) === 1819164, `paid for Dale: ${usd(sum(paid))} in ${paid.length} leads; key 18,191.64 in 5`)

const missed = results.filter((x) => x.result !== "found").length
console.log(`money key: ${results.length - missed} of ${results.length} found`)
writeFileSync(out, JSON.stringify({ at: new Date().toISOString(), case: C, title, results }, null, 1))
await browser.close()
process.exit(missed ? 1 : 0)
