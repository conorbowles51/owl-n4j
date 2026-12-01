// lx-phonechrono screenshots on the synthetic Demo case: node journeys/chrono-shots.mjs <prefix> <path>[,<path>...]
import { chromium } from "playwright"
import { readLogin, signIn, SYNTHETIC } from "./lib.mjs"

const [prefix, paths] = process.argv.slice(2)
const out = "/mnt/owl-data/fin-wt/headless/userfb/lx-phonechrono/shots"
const login = readLogin()
const browser = await chromium.launch()
const { context, page } = await signIn(browser, login)
for (const [i, path] of paths.split(",").entries()) {
  const caseId = path.split("/")[2]
  if (!SYNTHETIC.has(caseId)) throw new Error("refused: not a synthetic case")
  for (const [w, h] of [[1440, 900], [390, 844]]) {
    for (const scheme of ["light", "dark"]) {
      await page.setViewportSize({ width: w, height: h })
      await page.emulateMedia({ colorScheme: scheme })
      await page.evaluate((s) => { try { localStorage.setItem("owl-theme", s) } catch { /* no storage */ } }, scheme)
      await page.goto(`${login.url}${path}`, { waitUntil: "domcontentloaded" })
      await page.waitForTimeout(9000)
      const secure = await page.evaluate(() => window.isSecureContext)
      const file = `${out}/${prefix}-${i}-${w}-${scheme}.png`
      await page.screenshot({ path: file })
      console.log(file, "secure", secure, "url", page.url().replace(login.url, ""))
    }
  }
}
await context.close()
await browser.close()
