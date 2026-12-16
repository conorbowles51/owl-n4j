import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useMemo, useState } from "react"
import { Link, useParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { useCase } from "@/features/cases/hooks/use-cases"
import { PhonePageHeader } from "@/features/phones/common"
import { createExport, downloadExport, failureText, getExport } from "../api"
import { ExportLanguageChoice } from "./ExportLanguage"
import { languageTitle, type ExportLanguage } from "./export-language"
import { getTranslationReview, lineIsRight, makeRule, previewRule, saveLine, undoRule, type TranslatedChat, type TranslationReview, type UnsureLine } from "./api"
import { plural } from "./words"

/**
 * Translations in this case (pd-trans, design Translations): counts, words to check with one fix each, the lines the
 * machine was unsure of, and the export for counsel with the original and the English side by side.
 */

const n = (x: number) => x.toLocaleString("en-US")
const reviewKey = (caseId: string, limit: number) => ["translation-review", caseId, limit]

function Stat({ value, words }: { value: number; words: string }) {
  return (
    <div className="flex min-w-0 flex-col rounded-lg border bg-card px-4 py-3">
      <span className="font-mono text-2xl font-semibold">{n(value)}</span>
      <span className="text-xs text-muted-foreground">{words}</span>
    </div>
  )
}

function WordRow({ caseId, w, onChanged }: { caseId: string; w: { es: string; machine_english: string; lines: number }; onChanged: (note: string) => void }) {
  const [value, setValue] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // what the rule would change, shown before anything changes: every line using the word, not only the doubted ones
  const [preview, setPreview] = useState<{ english: string; lines: number; left: number; items: { translation_id: string; original: string; before: string; after: string }[] } | null>(null)
  const check = async () => {
    setBusy(true)
    setError(null)
    try {
      const p = await previewRule(caseId, w.es, w.machine_english, value)
      if (!p.lines) {
        setError(`No line has “${w.machine_english}” in its English for “${w.es}”. Correct those lines one at a time.`)
        return
      }
      setPreview({ english: value.trim(), lines: p.lines, left: p.left, items: p.items ?? [] })
    } catch (e) {
      setError(failureText(e, e instanceof Error && e.message ? e.message : "The lines could not be counted. Nothing changed."))
    } finally {
      setBusy(false)
    }
  }
  const use = async () => {
    if (!preview) return
    setBusy(true)
    setError(null)
    try {
      const got = await makeRule(caseId, w.es, w.machine_english, preview.english)
      setPreview(null)
      onChanged(`“${got.source_word}” is now “${got.english}” in ${plural(got.changed, "line", "lines")}.${got.left ? ` ${plural(got.left, "line uses", "lines use")} the word with other English; check ${got.left === 1 ? "it" : "them"} below.` : ""}`)
    } catch (e) {
      setError(failureText(e, e instanceof Error && e.message ? e.message : "The word rule could not be saved. Nothing changed."))
    } finally {
      setBusy(false)
    }
  }
  return (
    <tr className="border-t align-middle">
      <td className="py-2 pr-3 font-medium" lang="es">
        {w.es}
      </td>
      <td className="py-2 pr-3 text-muted-foreground">{w.machine_english}</td>
      <td className="py-2 pr-3 font-mono">{n(w.lines)}</td>
      <td className="py-2 pr-3">
        <label className="sr-only" htmlFor={`word-${w.es}`}>
          Your English for {w.es}
        </label>
        <input
          id={`word-${w.es}`}
          className="h-8 w-full min-w-28 rounded-md border bg-background px-2 text-sm"
          placeholder="your English"
          value={value}
          onChange={(e) => (setValue(e.target.value), setPreview(null))}
        />
        {preview && (
          <p role="status" className="mt-1 text-xs">
            “{w.es}” as “{preview.english}” changes {plural(preview.lines, "line", "lines")}.
            {preview.left ? ` ${plural(preview.left, "line uses", "lines use")} the word with other English and stay as they are.` : ""}
          </p>
        )}
        {preview && preview.items.length > 0 && (
          <ul className="mt-1 flex max-h-56 flex-col gap-1 overflow-y-auto text-xs" aria-label={`Lines “${w.es}” as “${preview.english}” changes`} data-testid="rule-lines">
            {preview.items.map((it) => (
              <li key={it.translation_id} className="rounded border bg-background px-2 py-1">
                <span className="block" lang="es">
                  {it.original}
                </span>
                <span className="block text-muted-foreground">
                  <s>{it.before}</s> {it.after}
                </span>
              </li>
            ))}
          </ul>
        )}
        {error && (
          <p role="alert" className="mt-1 text-xs">
            {error}
          </p>
        )}
      </td>
      <td className="py-2 text-right">
        {preview ? (
          <span className="flex justify-end gap-1">
            <Button size="sm" disabled={busy} onClick={() => void use()}>
              Change {plural(preview.lines, "line", "lines")}
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setPreview(null)}>
              Cancel
            </Button>
          </span>
        ) : (
          <Button size="sm" variant="outline" disabled={busy || !value.trim()} onClick={() => void check()}>
            See the lines it changes
          </Button>
        )}
      </td>
    </tr>
  )
}

function UnsureRow({ caseId, line, canEdit, onChanged }: { caseId: string; line: UnsureLine; canEdit: boolean; onChanged: () => void }) {
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(line.english)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
      onChanged()
    } catch (e) {
      setError(failureText(e, e instanceof Error && e.message ? e.message : "That could not be saved."))
    } finally {
      setBusy(false)
    }
  }
  const chat = line.thread_key ? `/cases/${caseId}/phones/${line.extraction_id}/records/conversations?thread=${encodeURIComponent(line.thread_key)}&at=${encodeURIComponent(line.event_uid)}` : null
  return (
    <div className="flex flex-wrap items-start gap-3 border-t py-2.5" data-testid="unsure-line">
      <div className="min-w-0 flex-1">
        <p className="text-sm" lang="es">
          {line.original}
        </p>
        <p className="text-sm text-muted-foreground">
          {line.english} <span className="ml-1 rounded border border-status-warning px-1 text-[11px] text-foreground">Machine, unsure{line.word ? ` of “${line.word}”` : ""}</span>
        </p>
        <p className="text-xs text-muted-foreground">{chat ? <Link className="underline-offset-2 hover:underline" to={chat}>{line.where}</Link> : line.where}</p>
        {editing && (
          <form
            className="mt-2 flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              void run(() => saveLine(caseId, line.translation_id, value))
            }}
          >
            <label className="sr-only" htmlFor={`line-${line.translation_id}`}>
              Your English for this line
            </label>
            <input id={`line-${line.translation_id}`} autoFocus className="h-8 min-w-64 flex-1 rounded-md border border-ring bg-background px-2 text-sm" value={value} onChange={(e) => setValue(e.target.value)} />
            <Button size="sm" type="submit" disabled={busy || !value.trim() || value.trim() === line.english.trim()}>
              Save
            </Button>
            <Button size="sm" variant="outline" type="button" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </form>
        )}
        {error && (
          <p role="alert" className="text-xs">
            {error}
          </p>
        )}
      </div>
      {canEdit && !editing && (
        <div className="flex gap-2">
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setEditing(true)}>
            Correct
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => void run(() => lineIsRight(caseId, line.translation_id))}>
            It is right
          </Button>
        </div>
      )}
    </div>
  )
}

/** Export for counsel: one chat, chats a person chooses, or every chat with English on one phone. */
function CounselExport({ caseId, chats }: { caseId: string; chats: TranslatedChat[] }) {
  const [what, setWhat] = useState<"one" | "some" | "phone">("one")
  const [one, setOne] = useState(chats[0]?.thread_key ?? "")
  const [some, setSome] = useState<Set<string>>(new Set())
  const phones = useMemo(() => {
    const m = new Map<string, { tag: string; extraction_id: string; chats: TranslatedChat[] }>()
    for (const c of chats) {
      const p = m.get(c.extraction_id) ?? { tag: c.tag, extraction_id: c.extraction_id, chats: [] }
      p.chats.push(c)
      m.set(c.extraction_id, p)
    }
    return [...m.values()]
  }, [chats])
  const [phone, setPhone] = useState(phones[0]?.extraction_id ?? "")
  useEffect(() => {
    if (!one && chats[0]) setOne(chats[0].thread_key)
    if (!phone && phones[0]) setPhone(phones[0].extraction_id)
  }, [chats, phones, one, phone])
  const chosen = what === "one" ? chats.filter((c) => c.thread_key === one) : what === "some" ? chats.filter((c) => some.has(c.thread_key)) : phones.find((p) => p.extraction_id === phone)?.chats ?? []
  const unsure = chosen.reduce((s, c) => s + c.unsure, 0)
  const unchecked = chosen.reduce((s, c) => s + c.unchecked, 0)
  const [id, setId] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const job = useQuery({
    queryKey: ["phone-export", caseId, id],
    queryFn: () => getExport(caseId, id!),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && (q.state.data.state === "done" || q.state.data.state === "failed") ? false : 1500),
  })
  const s = job.data
  const [language, setLanguage] = useState<ExportLanguage>("both")
  const lead = languageTitle(language)
  const title = what === "one" && chosen[0] ? `${lead}: ${chosen[0].tag} chat with ${chosen[0].title}` : what === "phone" && chosen[0] ? `${lead}: every chat with English on ${chosen[0].tag}` : `${lead}: chosen chats`
  const start = () => {
    setErr(null)
    setId(null)
    createExport(caseId, { case_id: caseId, threads: chosen.map((c) => c.thread_key) }, { title, counsel: true, language }, "pdf")
      .then((r) => setId(r.export_id))
      .catch((x) => setErr(failureText(x, "The export could not be started. Nothing was drawn.")))
  }
  if (!chats.length) {
    return (
      <aside className="flex flex-col gap-2 rounded-lg border bg-card p-4 text-sm" aria-labelledby="exp">
        <h2 id="exp" className="font-semibold">
          Export for counsel
        </h2>
        <p className="text-muted-foreground">No chat in this case has English yet. Open a Spanish chat and translate it first.</p>
      </aside>
    )
  }
  return (
    <aside className="flex flex-col gap-3 rounded-lg border bg-card p-4 text-sm" aria-labelledby="exp" data-testid="counsel-export">
      <h2 id="exp" className="font-semibold">
        Export for counsel
      </h2>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 text-xs font-semibold uppercase tracking-wider text-muted-foreground">What to export</legend>
        <label className="flex flex-wrap items-center gap-2">
          <input type="radio" name="what" checked={what === "one"} onChange={() => setWhat("one")} />
          The chat
          <select className="max-w-56 rounded border bg-background px-1 py-0.5 text-sm" value={one} onChange={(e) => (setOne(e.target.value), setWhat("one"))} aria-label="The chat to export">
            {chats.map((c) => (
              <option key={c.thread_key} value={c.thread_key}>
                {c.tag} · {c.title}, {plural(c.lines, "line", "lines")}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          <input type="radio" name="what" checked={what === "some"} onChange={() => setWhat("some")} />
          Chats I choose{what === "some" ? ` (${some.size})` : ""}
        </label>
        {what === "some" && (
          <div className="ml-6 flex max-h-40 flex-col gap-1 overflow-auto">
            {chats.map((c) => (
              <label key={c.thread_key} className="flex items-center gap-2 text-xs">
                <input type="checkbox" checked={some.has(c.thread_key)} onChange={(e) => setSome((x) => { const y = new Set(x); if (e.target.checked) y.add(c.thread_key); else y.delete(c.thread_key); return y })} />
                {c.tag} · {c.title}, {plural(c.lines, "line", "lines")}
              </label>
            ))}
          </div>
        )}
        <label className="flex flex-wrap items-center gap-2">
          <input type="radio" name="what" checked={what === "phone"} onChange={() => setWhat("phone")} />
          Every chat with English on
          <select className="rounded border bg-background px-1 py-0.5 text-sm" value={phone} onChange={(e) => (setPhone(e.target.value), setWhat("phone"))} aria-label="The phone">
            {phones.map((p) => (
              <option key={p.extraction_id} value={p.extraction_id}>
                {p.tag} ({p.chats.length})
              </option>
            ))}
          </select>
        </label>
      </fieldset>
      <ExportLanguageChoice value={language} onChange={(v) => (setLanguage(v), setId(null))} name="counsel-language" />
      <p className="text-xs text-muted-foreground">
        Every message of each chosen chat, with the date and time in the case's time zone and where each message sits in the report.
      </p>
      {unchecked > 0 && language !== "original" && (
        <p className="rounded-md border border-status-warning bg-status-warning/10 px-2 py-1.5 text-xs" data-testid="unchecked-warning">
          {plural(unchecked, "line", "lines")} in this export {unchecked === 1 ? "is" : "are"} the machine's English, not checked by a person
          {unsure ? `; ${n(unsure)} of them ${unsure === 1 ? "is" : "are"} “machine, unsure”` : ""}. They go out marked that way unless you check them first.
        </p>
      )}
      <div role="img" aria-label="Preview of an exported page: the original on the left, the English on the right" className="grid grid-cols-2 gap-2 rounded-md border bg-background p-2">
        {[0, 1].map((c) => (
          <div key={c} className="flex flex-col gap-1">
            {[90, 70, 80, 60, 75].map((w, i) => (
              <span key={i} className="h-1.5 rounded bg-muted-foreground/30" style={{ width: `${w - c * 5}%` }} />
            ))}
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={!chosen.length || (!!id && (!s || s.state === "queued" || s.state === "rendering"))}
          disabledReason={!chosen.length ? "Choose at least one chat to export." : "The PDF is being drawn."} onClick={start}>
          Export PDF
        </Button>
        {unsure > 0 && (
          <Button size="sm" variant="outline" asChild>
            <a href="#unsure">Check the {n(unsure)} {unsure === 1 ? "line" : "lines"} first</a>
          </Button>
        )}
      </div>
      {s && (s.state === "queued" || s.state === "rendering") && <p role="status" className="text-xs">Drawing the PDF ({Math.round(s.progress * 100)}%).</p>}
      {s?.state === "done" && s.file?.filename && (
        <button type="button" className="self-start text-xs underline underline-offset-2" onClick={() => downloadExport(caseId, s.export_id, s.file!.filename!).catch((x) => setErr(failureText(x, "The file could not be fetched.")))}>
          Download {s.file.filename}
        </button>
      )}
      {s?.state === "failed" && <p role="alert" className="text-xs">The PDF could not be drawn: {s.error}</p>}
      {err && <p role="alert" className="text-xs">{err}</p>}
    </aside>
  )
}

export default function TranslationsPage() {
  const { id: caseId = "" } = useParams()
  const qc = useQueryClient()
  const caseQ = useCase(caseId)
  const canEdit = useCasePermissions(caseQ.data).canEdit
  const [limit, setLimit] = useState(4)
  const [note, setNote] = useState<string | null>(null)
  const q = useQuery({ queryKey: reviewKey(caseId, limit), queryFn: () => getTranslationReview(caseId, limit), enabled: !!caseId })
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["translation-review", caseId] })
    void qc.invalidateQueries({ queryKey: ["phone-translation", caseId] })
  }
  const d: TranslationReview | undefined = q.data
  const langs = d?.counts.languages.length ? d.counts.languages.join(", ") : "other languages"
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PhonePageHeader caseId={caseId} page="Translations" />
      <div className="flex flex-col gap-4 overflow-auto px-6 py-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-xl font-semibold">Translations in this case</h1>
            <p className="text-sm text-muted-foreground">Check the machine's English before it goes to counsel. Fix a word once and every line that uses it is fixed.</p>
          </div>
          {d && (
            <p className="text-right text-xs text-muted-foreground">
              Spanish to English, {d.setting.mode === "asked" ? "when someone asks" : "as each phone is read"}, shown beside the original
              <br />
              <Link className="underline" to={`/cases/${caseId}/phones/set-up`}>
                Change for this case
              </Link>
            </p>
          )}
        </div>
        {q.isError && <p role="alert">{failureText(q.error, "The translations could not be read. Reload the page to try again.")}</p>}
        {q.isPending && <p role="status" className="text-sm text-muted-foreground">Counting the translations in this case.</p>}
        {d && (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="translation-counts">
              <Stat value={d.counts.translated} words={`lines translated from ${langs}`} />
              <Stat value={d.counts.corrected_by_person + d.counts.changed_by_rule} words={`corrected by a person${d.counts.changed_by_rule ? `, ${n(d.counts.changed_by_rule)} of them by a word rule` : ""}`} />
              <Stat value={d.counts.unsure} words="the machine was unsure of" />
              <Stat value={d.counts.words_to_check} words="words to check" />
            </div>
            {d.counts.not_scored_yet > 0 && (
              <p className="text-xs text-muted-foreground">
                {plural(d.counts.not_scored_yet, "line has", "lines have")} not been checked for the machine's doubts yet. This runs on this server when it is not busy; the counts grow as it goes.
              </p>
            )}
            {note && (
              <p role="status" className="text-sm">
                {note}
              </p>
            )}
            <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
              <div className="flex min-w-0 flex-col gap-4">
                <section className="rounded-lg border bg-card p-4" aria-labelledby="words">
                  <h2 id="words" className="font-semibold">
                    Words to check · {n(d.words.open_total + d.words.rules.length)}
                  </h2>
                  <p className="text-xs text-muted-foreground">Words the machine was unsure of in many lines, with its English beside them. Type your English to see each line it would change before anything changes.</p>
                  {d.words.open.length + d.words.rules.length === 0 ? (
                    <p className="mt-2 text-sm text-muted-foreground">
                      {d.counts.not_scored_yet ? "No word yet: the machine's doubts are still being read." : "No word the machine doubted appears in more than one line."}
                    </p>
                  ) : (
                    <table className="mt-2 w-full text-sm">
                      <caption className="sr-only">Words to check</caption>
                      <thead>
                        <tr className="text-left text-xs text-muted-foreground">
                          <th scope="col" className="pb-1 font-medium">
                            Original, as written
                          </th>
                          <th scope="col" className="pb-1 font-medium">
                            The machine's English
                          </th>
                          <th scope="col" className="pb-1 font-medium">
                            Lines unsure
                          </th>
                          <th scope="col" className="pb-1 font-medium">
                            Your English
                          </th>
                          <th scope="col" className="pb-1" />
                        </tr>
                      </thead>
                      <tbody>
                        {d.words.rules.map((r) => (
                          <tr key={r.rule_id} className="border-t" data-testid="word-rule">
                            <td className="py-2 pr-3 font-medium" lang="es">
                              {r.es}
                            </td>
                            <td className="py-2 pr-3 text-muted-foreground">{r.machine_english}</td>
                            <td className="py-2 pr-3" />
                            <td className="py-2 pr-3">{r.english}</td>
                            <td className="py-2 text-right text-xs">
                              <span className="text-muted-foreground">
                                Used in {plural(r.lines, "line", "lines")}
                                {r.by ? `, by ${r.by}` : ""} ·{" "}
                              </span>
                              {canEdit && (
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() =>
                                    void undoRule(caseId, r.rule_id)
                                      .then((g) => {
                                        setNote(`Undid “${r.es}” as “${r.english}”: ${plural(g.undone, "line", "lines")} back as before.${g.kept ? ` ${plural(g.kept, "line was", "lines were")} changed by a person since and kept.` : ""}`)
                                        refresh()
                                      })
                                      .catch((e) => setNote(failureText(e, "The word rule could not be undone.")))
                                  }
                                >
                                  Undo
                                </Button>
                              )}
                            </td>
                          </tr>
                        ))}
                        {canEdit &&
                          d.words.open.map((w) => (
                            <WordRow
                              key={w.es}
                              caseId={caseId}
                              w={w}
                              onChanged={(t) => {
                                setNote(t)
                                refresh()
                              }}
                            />
                          ))}
                        {!canEdit &&
                          d.words.open.map((w) => (
                            <tr key={w.es} className="border-t">
                              <td className="py-2 pr-3 font-medium" lang="es">
                                {w.es}
                              </td>
                              <td className="py-2 pr-3 text-muted-foreground">{w.machine_english}</td>
                              <td className="py-2 pr-3 font-mono">{n(w.lines)}</td>
                              <td className="py-2 pr-3 text-xs text-muted-foreground" colSpan={2}>
                                People who can edit this case fix words.
                              </td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  )}
                  {d.words.open_total > d.words.open.length && <p className="mt-1 text-xs text-muted-foreground">Showing the {n(d.words.open.length)} words in most lines of {n(d.words.open_total)}.</p>}
                </section>
                <section id="unsure" className="rounded-lg border bg-card p-4" aria-labelledby="unsure-h">
                  <div className="flex items-baseline justify-between gap-2">
                    <h2 id="unsure-h" className="font-semibold">
                      Lines the machine was unsure of · {n(d.unsure.total)}
                    </h2>
                    {d.unsure.total > d.unsure.items.length && (
                      <Button size="sm" variant="link" onClick={() => setLimit(Math.min(200, Math.max(50, limit * 4)))}>
                        Show {d.unsure.total > 200 ? "the next 200" : `all ${n(d.unsure.total)}`}
                      </Button>
                    )}
                  </div>
                  {d.unsure.items.length === 0 ? (
                    <p className="mt-2 text-sm text-muted-foreground">{d.counts.not_scored_yet ? "None found yet: the machine's doubts are still being read." : "No line is left that the machine was unsure of and nobody has checked."}</p>
                  ) : (
                    d.unsure.items.map((l) => <UnsureRow key={l.translation_id} caseId={caseId} line={l} canEdit={canEdit} onChanged={refresh} />)
                  )}
                  {d.unsure.total > d.unsure.items.length && d.unsure.items.length > 4 && <p className="mt-1 text-xs text-muted-foreground">Showing {n(d.unsure.items.length)} of {n(d.unsure.total)}, most doubtful first.</p>}
                </section>
              </div>
              <CounselExport caseId={caseId} chats={d.chats.items} />
            </div>
          </>
        )}
      </div>
    </div>
  )
}
