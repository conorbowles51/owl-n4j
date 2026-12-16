import { useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { dayText, mattersUrl, minorText, parseMinor, type Matter, type StatedLine } from "../../lib/matters"
import { readSchedule, waysInUrl } from "../../lib/ways-in"
import { TargetFields } from "./MatterChooser"
import { SourcePicker } from "./OwedSection"

const field = "max-w-full rounded border bg-background px-2 py-1 text-sm"
type Row = { text: string; amount: string; from: string; to: string }
const EMPTY: Row = { text: "", amount: "", from: "", to: "" }

const used = (r: Row) => !!(r.text.trim() || r.amount.trim() || r.from || r.to)

/** From a stated figure: one figure, or a loss schedule line by line, kept exactly as stated with its document. Each
 * line is then tested against the records on The total. */
export function FromStated({ caseId, matters, canEdit, onStarted }: {
  caseId: string
  matters: Matter[]
  canEdit: boolean
  onStarted: (matter: Matter) => void
}) {
  const client = useQueryClient()
  const [rows, setRows] = useState<Row[]>([EMPTY])
  const [currency, setCurrency] = useState("USD")
  const [source, setSource] = useState({ fileId: "", page: "", missing: false })
  const [copied, setCopied] = useState("")
  const [left, setLeft] = useState<string[]>([])
  const [target, setTarget] = useState("")
  const [title, setTitle] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  if (!canEdit) return <p className="text-sm text-muted-foreground">You can view this case. Someone who can edit it can enter a stated figure.</p>

  const filled = rows.filter(used)
  const amounts = filled.map((r) => parseMinor(r.amount.replace(/^\$\s*/, "")))
  const badAmount = amounts.some((a) => a == null || a === 0)
  const total = amounts.reduce<number>((sum, a) => sum + (a ?? 0), 0)
  const page = /^\d+$/.test(source.page.trim()) ? Number(source.page) : 0
  const why =
    filled.length === 0
      ? "Enter at least one figure."
      : filled.some((r) => !r.text.trim())
        ? "Say what each figure is for."
        : badAmount
          ? "Enter each amount in figures, such as 28,200.00."
          : filled.some((r) => r.from && r.to && r.from > r.to)
            ? "A line ends before it starts. Check its dates."
            : !/^[A-Z]{3}$/.test(currency)
              ? "Enter the currency as three letters, such as USD."
              : !source.missing && !(source.fileId && page > 0)
                ? "Choose the document and page the figures come from, or mark them as not in the production."
                : ""
  const into = matters.find((m) => m.id === target)
  const set = (i: number, change: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...change } : r)))

  const save = async () => {
    setBusy(true)
    setError("")
    try {
      const matter = (await fetchAPI(waysInUrl(caseId, "start"), {
        method: "POST",
        body: {
          way: "stated",
          ...(into ? { matter_id: into.id, expected_revision: into.revision } : title.trim() ? { title: title.trim() } : {}),
          stated: filled.map((r, i) => ({
            text: r.text.trim(),
            amount_minor: amounts[i],
            currency,
            ...(r.from ? { date_from: r.from } : {}),
            ...(r.to ? { date_to: r.to } : {}),
            ...(source.missing ? { not_in_production: true } : { source: { evidence_file_id: source.fileId, page } }),
          })),
        },
      })) as Matter
      await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
      onStarted(matter)
    } catch (e) {
      setError(e instanceof Error ? e.message : "The figures could not be saved. Nothing was saved.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4" data-tour="way-in-stated">
      <p className="text-sm text-muted-foreground">
        Enter one figure, or a loss schedule line by line. Each is kept exactly as stated and tested against the records. Entering it
        changes no total and no check.
      </p>
      <details className="rounded border p-2 text-sm" data-tour="way-in-stated-paste">
        <summary className="cursor-pointer font-medium">Copy lines from a schedule</summary>
        <label className="mt-2 grid gap-1">
          One line for each figure, with its amount last
          <textarea
            className={`${field} min-h-24 w-full`}
            value={copied}
            placeholder={"Transfers from her checking account, January to December 2025  28,200.00"}
            onChange={(e) => setCopied(e.target.value)}
          />
        </label>
        <Button
          size="sm"
          variant="outline"
          className="mt-2"
          disabled={!copied.trim()}
          onClick={() => {
            const read = readSchedule(copied)
            if (read.lines.length) {
              setRows([...rows.filter(used), ...read.lines.map((l) => ({ ...EMPTY, ...l }))])
              setCopied(read.without.join("\n"))
            }
            setLeft(read.without)
          }}
        >
          Add these lines
        </Button>
        {left.length > 0 && (
          <p role="status" className="mt-2 text-xs">
            {left.length} {left.length === 1 ? "line has" : "lines have"} no amount at the end and {left.length === 1 ? "was" : "were"} not added: {left.join(" | ")}
          </p>
        )}
      </details>
      <ol className="space-y-2" data-tour="way-in-stated-lines">
        {rows.map((r, i) => (
          <li key={i} className="flex flex-wrap items-end gap-2 rounded border p-2 text-sm">
            <label className="grid min-w-0 flex-1 basis-64 gap-1">
              What the figure is for, as stated
              <input className={`${field} w-full`} value={r.text} maxLength={500} onChange={(e) => set(i, { text: e.target.value })} />
            </label>
            <label className="grid gap-1">
              Amount stated
              <input className={`${field} w-32 text-right tabular-nums`} inputMode="decimal" value={r.amount} placeholder="0.00" onChange={(e) => set(i, { amount: e.target.value })} />
            </label>
            <label className="grid gap-1">
              From (if stated)
              <input type="date" className={field} value={r.from} onChange={(e) => set(i, { from: e.target.value })} />
            </label>
            <label className="grid gap-1">
              To (if stated)
              <input type="date" className={field} value={r.to} onChange={(e) => set(i, { to: e.target.value })} />
            </label>
            {rows.length > 1 && (
              <Button size="sm" variant="ghost" aria-label={`Remove line ${i + 1}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}>
                Remove
              </Button>
            )}
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Button size="sm" variant="outline" disabled={rows.length >= 200} disabledReason="Up to 200 lines can be saved at once. Save these, then add the rest." onClick={() => setRows([...rows, EMPTY])}>
          Add a line
        </Button>
        <label className="flex items-center gap-1">
          Currency
          <input className={`${field} w-16 uppercase`} maxLength={3} value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
        </label>
        {filled.length > 0 && !badAmount && (
          <span>
            {filled.length} {filled.length === 1 ? "line adds" : "lines add"} up to <span className="font-medium tabular-nums">{minorText(total, currency)}</span>
          </span>
        )}
      </div>
      <div className="text-sm">
        <SourcePicker caseId={caseId} value={source} onChange={setSource} missingText="The document is not in the production" example="loss schedule" />
      </div>
      <TargetFields matters={matters} target={target} onTarget={setTarget} title={title} onTitle={setTitle} />
      {error && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
      <Button size="sm" disabled={busy || why !== ""} disabledReason={why || undefined} onClick={() => void save()} data-tour="way-in-save">
        {busy ? "Saving…" : into ? `Add to ${into.title}` : "Start the matter with these figures"}
      </Button>
      {why && <p className="text-xs text-muted-foreground">{why}</p>}
    </div>
  )
}

/** The stated lines a matter already holds, with their document, each removable with a reason kept in the history. */
export function StatedLines({ caseId, matter, canEdit }: { caseId: string; matter: Matter; canEdit: boolean }) {
  const client = useQueryClient()
  const [error, setError] = useState("")
  const lines: StatedLine[] = matter.stated ?? []
  if (!lines.length) return null
  const totals: Record<string, number> = {}
  for (const l of lines) totals[l.currency] = (totals[l.currency] ?? 0) + l.amount_minor
  const remove = async (line: StatedLine) => {
    setError("")
    try {
      await fetchAPI(mattersUrl(caseId, `/${matter.id}/changes`), {
        method: "POST",
        body: { expected_revision: matter.revision, reason: `Removed stated line ${line.line}`, remove_stated: line.id },
      })
      await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
    } catch (e) {
      setError(e instanceof Error ? e.message : "The line could not be removed.")
    }
  }
  return (
    <section aria-label="Figures stated by someone else" className="space-y-2 rounded border bg-card p-3" data-tour="stated-lines">
      <h3 className="text-sm font-semibold">
        Figures to test in {matter.title}: {lines.length} {lines.length === 1 ? "line" : "lines"},{" "}
        <span className="tabular-nums">{Object.entries(totals).map(([c, v]) => minorText(v, c)).join(" and ")}</span> as stated
      </h3>
      <ul className="space-y-1 text-sm">
        {lines.map((l) => (
          <li key={l.id} className="flex flex-wrap items-baseline gap-2 border-t pt-1 first:border-t-0">
            <span className="w-6 shrink-0 font-medium">{l.line}</span>
            <span className="min-w-0 flex-1 basis-48 break-words">
              {l.text}
              {(l.date_from || l.date_to) && (
                <span className="text-muted-foreground">
                  {" "}
                  · {l.date_from && `from ${dayText(l.date_from)}`} {l.date_to && `to ${dayText(l.date_to)}`}
                </span>
              )}
              <span className="text-muted-foreground">
                {" "}
                ·{" "}
                {l.source ? (
                  <a
                    className="text-primary underline underline-offset-2"
                    href={`/cases/${caseId}/evidence?${new URLSearchParams({ file: l.source.evidence_file_id, page: String(l.source.page) })}`}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {l.source.file}, page {l.source.page}
                  </a>
                ) : (
                  "document not in the production"
                )}
                {l.set_by && ` · entered by ${l.set_by}`}
              </span>
            </span>
            <span className="tabular-nums">{minorText(l.amount_minor, l.currency)}</span>
            {canEdit && (
              <Button size="sm" variant="ghost" aria-label={`Remove stated line ${l.line}`} onClick={() => void remove(l)}>
                Remove
              </Button>
            )}
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
    </section>
  )
}
