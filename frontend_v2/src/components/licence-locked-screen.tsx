import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"

export interface LicenceStatus {
  locked: boolean
  message?: string | null
  expires?: number
  export_open?: boolean
}

const CHECK_MS = 30_000

/** Covers Loupe while its licence is not valid. The API refuses every request; this only says why. */
export function LicenceLockedScreen({ first, read, onOpen }: {
  first: LicenceStatus
  read: () => Promise<LicenceStatus | null>
  onOpen: () => void
}) {
  const [status, setStatus] = useState(first)
  const [checking, setChecking] = useState(false)
  const [checked, setChecked] = useState("")

  async function check() {
    setChecking(true)
    const now = await read()
    setChecking(false)
    if (now && !now.locked) return onOpen()
    if (now) setStatus(now)
    setChecked(now ? "Loupe is still locked." : "Loupe did not answer. Try again in a minute.")
  }

  useEffect(() => {
    const timer = window.setInterval(async () => {
      const now = await read()
      if (now && !now.locked) onOpen()
      else if (now) setStatus(now)
    }, CHECK_MS)
    return () => window.clearInterval(timer)
  }, [read, onOpen])

  return (
    <div role="alertdialog" aria-modal="true" aria-labelledby="licence-title" aria-describedby="licence-reason"
      data-tour="licence-locked" className="fixed inset-0 z-[1000] overflow-y-auto bg-background text-foreground">
      <div className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-4 px-6 py-10">
        <h1 id="licence-title" className="text-xl font-semibold">Loupe is locked</h1>
        <p id="licence-reason" className="text-sm leading-relaxed">{status.message}</p>
        {status.expires && (
          <p className="text-sm text-muted-foreground">
            Licence end date: {new Date(status.expires * 1000).toLocaleDateString(undefined, { dateStyle: "long" })}
          </p>
        )}
        {status.export_open && <ExportCases />}
        <div className="flex items-center gap-3">
          <Button data-tour="licence-check" disabled={checking} onClick={() => void check()}>
            {checking ? "Checking" : "Check again"}
          </Button>
          <span role="status" className="text-sm text-muted-foreground">{checked}</span>
        </div>
      </div>
    </div>
  )
}

interface CaseRow { id: string; title: string }
interface ExportRow { id: string; status: string }
const RUNNING = ["queued", "running", "cancelling"]

async function call<T>(url: string, method = "GET"): Promise<{ status: number; body: T | null }> {
  const answer = await fetch(url, { method, credentials: "include" })
  return { status: answer.status, body: answer.ok ? ((await answer.json()) as T) : null }
}

/** The one thing left open after expiry on a licence that allows it: a case's own export. */
function ExportCases() {
  const [cases, setCases] = useState<CaseRow[] | null>(null)
  const [signIn, setSignIn] = useState(false)
  const [latest, setLatest] = useState<Record<string, ExportRow | string>>({})

  useEffect(() => {
    let left = false
    void call<CaseRow[] | { cases: CaseRow[] }>("/api/cases").then(({ status, body }) => {
      if (left) return
      if (status === 401) setSignIn(true)
      else setCases(Array.isArray(body) ? body : (body?.cases ?? []))
    }).catch(() => undefined)
    return () => { left = true }
  }, [])

  async function refresh(id: string) {
    const { body } = await call<{ exports: ExportRow[] }>(`/api/cases/${id}/exports`)
    if (body?.exports[0]) setLatest((was) => ({ ...was, [id]: body.exports[0] }))
  }

  async function start(id: string) {
    const { status } = await call(`/api/cases/${id}/exports`, "POST")
    if (status === 202 || status === 409) await refresh(id)
    else setLatest((was) => ({ ...was, [id]: "You cannot export this case. Ask its owner." }))
  }

  if (signIn) return <a className="text-sm text-primary underline underline-offset-4" href="/login">Sign in to export your cases</a>
  if (!cases) return null
  return (
    <section aria-label="Export your cases" data-tour="licence-export" className="space-y-2">
      <h2 className="text-sm font-semibold">Export your cases</h2>
      <ul className="divide-y divide-border rounded-md border border-border">
        {cases.map((item) => {
          const row = latest[item.id]
          const running = typeof row === "object" && RUNNING.includes(row.status)
          return (
            <li key={item.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
              <span className="min-w-0 break-words">{item.title}</span>
              {typeof row === "string" ? <span className="text-muted-foreground">{row}</span>
                : row?.status === "complete"
                  ? <a className="text-primary underline" href={`/api/cases/${item.id}/exports/${row.id}/download`}>Download</a>
                  : <Button size="sm" variant="outline" onClick={() => void (running ? refresh(item.id) : start(item.id))}>
                      {running ? "Exporting. Refresh" : row ? "Export stopped. Try again" : "Export"}
                    </Button>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
