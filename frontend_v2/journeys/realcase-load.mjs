#!/usr/bin/env node
// Load the realistic demo cases (lx-realcase) through the app's own paths, as the jobs login over plain http. Every
// case it touches must have "(synthetic)" in its title, checked through the API before any write; every PDF it
// uploads must carry the builder's SYNTHETIC mark. Prints counts and page lines only.
//   node journeys/realcase-load.mjs create --title "<title> (synthetic)"
//   node journeys/realcase-load.mjs retitle --case <id> --title "<new title (synthetic, ...)>"
//   node journeys/realcase-load.mjs upload --case <id> --path <folder> [--minutes 120]     Evidence > Upload > Folder
//   node journeys/realcase-load.mjs statements --case <id> --path <folder> [--from 0]       Financial > Add statements, 20 at a time
//   node journeys/realcase-load.mjs process --case <id> --n <count> [--match <regex>] [--folders-only yes]  start reading
//   node journeys/realcase-load.mjs count --case <id>                                       files by status
//   node journeys/realcase-load.mjs foldermail --case <id>                                  messages into monthly folders
//   node journeys/realcase-load.mjs shot --case <id> --view financial --out <png>           screenshot and button names
import { readdirSync, readFileSync, statSync } from "node:fs"
import { join } from "node:path"
import { chromium } from "playwright"
import { readLogin, signIn } from "./lib.mjs"

const [cmd] = process.argv.slice(2)
const arg = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`)
  return i > 0 ? process.argv[i + 1] : fallback
}
const stamp = () => new Date().toISOString()
const files = (dir) => readdirSync(dir).flatMap((n) => (statSync(join(dir, n)).isDirectory() ? files(join(dir, n)) : [join(dir, n)]))
const synthetic = (t) => /\(synthetic[),]/i.test(t)
const markedFolder = (dir) => {
  const all = files(dir)
  const unmarked = all.filter((f) => /\.(pdf|eml|csv|txt|xml)$/i.test(f) && !readFileSync(f).includes("SYNTHETIC"))
  if (!all.length || unmarked.length) {
    console.error(`refused: ${unmarked.length} of ${all.length} files lack the SYNTHETIC mark`)
    process.exit(2)
  }
  return all
}

const login = readLogin()
const browser = await chromium.launch()
const { context } = await signIn(browser, login)
const page = await context.newPage()
await page.goto(`${login.url}/cases`, { waitUntil: "domcontentloaded" })
if ((await page.evaluate(() => window.isSecureContext)) !== false) throw new Error("isSecureContext was not false")
const req = async (method, path, body) => page.evaluate(async ([m, p, b]) => {
  for (let tryNo = 0; tryNo < 3; tryNo += 1) {
    const r = await fetch(p, { method: m, credentials: "include", headers: b ? { "Content-Type": "application/json" } : {}, body: b ? JSON.stringify(b) : undefined })
      .catch(() => null)
    if (!r || (r.status >= 500 && tryNo < 2)) { await new Promise((d) => setTimeout(d, 30000)); continue }
    const t = await r.text()
    let j = null
    try { j = JSON.parse(t) } catch { j = t.slice(0, 300) }
    return { status: r.status, body: j }
  }
  return { status: 0, body: null }
}, [method, path, body])
const guard = async (id) => {
  const r = await req("GET", `/api/cases/${id}`)
  const title = String(r.body?.title || "")
  if (r.status !== 200 || !synthetic(title)) {
    console.error(`refused: case ${id} is not a synthetic case (${r.status})`)
    await browser.close()
    process.exit(2)
  }
  return title
}

let code = 0
try {
  if (cmd === "create") {
    const title = arg("title", "")
    if (!synthetic(title)) throw new Error("the title must say (synthetic)")
    const r = await req("POST", "/api/cases", { title })
    console.log(`${stamp()} create ${r.status} ${r.body?.id ?? JSON.stringify(r.body).slice(0, 200)}`)
    code = r.status === 201 ? 0 : 1
  } else if (cmd === "retitle") {
    const id = arg("case")
    await guard(id)
    const title = arg("title", "")
    if (!synthetic(title)) throw new Error("the new title must say (synthetic")
    const r = await req("PATCH", `/api/cases/${id}`, { title })
    console.log(`${stamp()} retitle ${r.status} ${r.body?.title ?? JSON.stringify(r.body).slice(0, 200)}`)
    code = r.status === 200 ? 0 : 1
  } else if (cmd === "count") {
    const id = arg("case")
    await guard(id)
    const r = await req("GET", `/api/evidence?case_id=${id}`)
    const by = {}
    for (const f of r.body?.files ?? []) by[f.status] = (by[f.status] ?? 0) + 1
    console.log(`${stamp()} files ${JSON.stringify(by)}`)
  } else if (cmd === "process") {
    const id = arg("case")
    await guard(id)
    const n = Number(arg("n", "0"))
    const match = new RegExp(arg("match", "."))
    const r = await req("GET", `/api/evidence?case_id=${id}&status=unprocessed`)
    // --folders-only yes: only files uploaded in folders, so statements handed to Financial (top level, read by its own
    // queue) are left to it
    const foldersOnly = arg("folders-only", "") === "yes"
    const pick = (r.body?.files ?? []).filter((f) => match.test(f.original_filename) && (!foldersOnly || f.folder_id)).slice(0, n)
    if (!pick.length) console.log(`${stamp()} process: nothing unread matches`)
    else {
      const p = await req("POST", "/api/evidence/process/background", { case_id: id, file_ids: pick.map((f) => f.id) })
      console.log(`${stamp()} process ${p.status} files=${pick.length} ${JSON.stringify(p.body).slice(0, 200)}`)
      code = p.status === 200 ? 0 : 1
    }
  } else if (cmd === "upload") {
    const id = arg("case")
    await guard(id)
    const path = arg("path")
    const n = markedFolder(path).length
    await page.goto(`${login.url}/cases/${id}/evidence`, { waitUntil: "domcontentloaded" })
    await page.getByRole("button", { name: /^Upload/ }).first().click({ timeout: 240000 })
    const chooser = page.waitForEvent("filechooser")
    await page.getByRole("menuitem", { name: "Folder", exact: true }).click()
    await (await chooser).setFiles(path, { timeout: 30 * 60_000 })
    if (await page.getByRole("menu").count()) await page.keyboard.press("Escape")
    console.log(`${stamp()} folder of ${n} files handed to the page`)
    const deadline = Date.now() + Number(arg("minutes", "120")) * 60_000
    let last = ""
    code = 1
    while (Date.now() < deadline) {
      const texts = await page.getByText(/^(Checking files before upload|Sending |All [\d,]+ files arrived|Registering )/).allTextContents().catch(() => [])
      for (const t of texts) if (t !== last) console.log(`${stamp()} ${(last = t)}`)
      const receipt = await page.getByText(/Uploaded [\d,]+ files?\./).first().textContent({ timeout: 300 }).catch(() => "")
      if (receipt) { console.log(`${stamp()} receipt: ${receipt}`); code = 0; break }
      const alert = await page.getByRole("alert").first().textContent({ timeout: 300 }).catch(() => "")
      if (alert && /could not|failed|changed|missing|refused|Reselect|stopped/i.test(alert)) { console.log(`${stamp()} page error: ${alert.slice(0, 200)}`); break }
      await page.waitForTimeout(2000)
    }
  } else if (cmd === "statements") {
    const id = arg("case")
    await guard(id)
    const all = markedFolder(arg("path")).filter((f) => f.endsWith(".pdf")).sort()
    const from = Number(arg("from", "0"))
    await page.goto(`${login.url}/cases/${id}/financial`, { waitUntil: "domcontentloaded" })
    for (let i = from; i < all.length; i += 20) {
      const batch = all.slice(i, i + 20)
      const input = page.locator('input[aria-label="Statement PDFs"]')
      for (const name of [/^Add statements$/, /^Add or review statements$/, /^Open statement files$/]) {
        if (await input.count()) break
        const button = page.getByRole("button", { name }).first()
        if (await button.isVisible({ timeout: 60000 }).catch(() => false)) await button.click()
        await page.waitForTimeout(3000)
      }
      await input.waitFor({ state: "attached", timeout: 240000 })
      await input.setInputFiles(batch)
      console.log(`${stamp()} statements ${i}-${i + batch.length - 1} handed to Financial`)
      const deadline = Date.now() + 30 * 60_000
      await page.waitForTimeout(5000)
      while (Date.now() < deadline) {
        const busy = await page.getByText(/^(Waiting|Uploading selection|Starting reading|Uploaded — waiting to read)/).count().catch(() => 0)
        const queued = await page.getByText(/^Reading queued$/).count().catch(() => 0)
        if (!busy && queued >= batch.length) break
        if (!busy) break
        await page.waitForTimeout(5000)
      }
      const errors = await page.getByText(/^(Needs attention|Upload needs attention|Stopped)$/).allTextContents().catch(() => [])
      console.log(`${stamp()} batch ${i / 20 + 1} settled; problem lines: ${errors.length}`)
      // A file that needs attention is the review queue's business (a held statement is one by design; a reading that
      // failed is retried from there), so the upload goes on and the count is reported.
      if (errors.length) { console.log(errors.slice(0, 3).map((t) => t.slice(0, 160)).join(" | ")); code = 1 }
    }
  } else if (cmd === "foldermail") {
    // A mailbox export keeps its messages in monthly folders; every .eml at one folder goes into <folder>/<YYYY-MM>
    const id = arg("case")
    await guard(id)
    const r = await req("GET", `/api/evidence?case_id=${id}`)
    const mails = (r.body?.files ?? []).filter((f) => /^\d{8}-\d{4}-\d{4}\.eml$/.test(f.original_filename))
    const monthOf = (f) => `${f.original_filename.slice(0, 4)}-${f.original_filename.slice(4, 6)}`
    const counts = {}
    for (const f of mails) counts[f.folder_id] = (counts[f.folder_id] ?? 0) + 1
    const parent = Object.entries(counts).sort((x, y) => y[1] - x[1])[0][0]  // the mailbox folder holds most of them
    const made = {}
    for (const f of mails) if (f.folder_id !== parent) made[monthOf(f)] = f.folder_id  // months sorted on an earlier run
    let moved = 0
    const byMonth = {}
    for (const f of mails) if (f.folder_id === parent) (byMonth[monthOf(f)] ??= []).push(f.id)
    for (const [month, ids] of Object.entries(byMonth).sort()) {
      if (!made[month]) {
        const c = await req("POST", "/api/evidence-folders", { case_id: id, name: month, parent_id: parent })
        if (c.status !== 201) throw new Error(`folder ${month}: ${c.status} ${JSON.stringify(c.body).slice(0, 200)}`)
        made[month] = c.body.id
      }
      const m = await req("PUT", `/api/evidence-folders/files/move-batch?new_folder_id=${made[month]}`, ids)
      if (m.status !== 200) throw new Error(`move ${month}: ${m.status} ${JSON.stringify(m.body).slice(0, 200)}`)
      moved += ids.length
      console.log(`${stamp()} ${month}: ${ids.length}`)
    }
    console.log(`${stamp()} foldermail: ${moved} messages moved; ${Object.keys(made).length} monthly folders`)
  } else if (cmd === "shot") {
    const id = arg("case")
    await guard(id)
    await page.goto(`${login.url}/cases/${id}/${arg("view", "financial")}`, { waitUntil: "domcontentloaded" })
    await page.waitForTimeout(Number(arg("wait", "20000")))
    await page.screenshot({ path: arg("out") })
    const buttons = await page.getByRole("button").allTextContents()
    console.log(`${stamp()} buttons: ${buttons.map((b) => b.trim()).filter(Boolean).slice(0, 60).join(" | ")}`)
  } else {
    console.error("commands: create, retitle, upload, statements, process, count, shot")
    code = 2
  }
} catch (e) {
  console.log(`${stamp()} FAILED ${String(e?.message ?? e).split("\n")[0].slice(0, 300)}`)
  code = 1
} finally {
  await browser.close()
}
process.exit(code)
