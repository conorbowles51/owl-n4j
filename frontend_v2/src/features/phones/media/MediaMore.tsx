import { useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { checkMediaDownload, requestOriginals, type MediaDownloadFacts, type MediaFilter } from "../api"
import { BatchReading } from "./BatchReading"
import { ImageSearch } from "./ImageSearch"
import { OriginalsJobs } from "./OriginalsJobs"
import { sizeWords } from "./media-tools"
import type { useMediaBlur } from "./use-media-blur"

const n = (v: number) => v.toLocaleString("en-US")

/**
 * The page's less used tools, folded behind one button at the end of the line of controls (one line of controls,
 * pd-media): blur pictures until opened, download the files shown as a zip with their hashes, find pictures by what
 * they show, and read the words in all of them. Each says how much before it starts.
 */
export function MediaMore({ caseId, filter, blur, total, onOpen }: {
  caseId: string; filter: MediaFilter; blur: ReturnType<typeof useMediaBlur>; total: number | null
  /** Open a picture found by what it shows. */
  onOpen: (fileUid: string) => void
}) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const client = useQueryClient()
  const [plan, setPlan] = useState<MediaDownloadFacts | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!open) return
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false) }
    document.addEventListener("mousedown", away)
    document.addEventListener("keydown", esc)
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc) }
  }, [open])
  const ask = async () => {
    setError(null)
    try { setPlan(await checkMediaDownload(filter, [])) } catch (e) { setError(e instanceof Error ? e.message : "The download could not be checked.") }
  }
  const make = async () => {
    setBusy(true); setError(null)
    try {
      const job = await requestOriginals(filter, [], "Pictures, video and audio shown")
      await client.invalidateQueries({ queryKey: ["phone-originals", caseId] })
      setPlan(null)
      setNote(`Making the zip of ${n(job.files_total)} ${job.files_total === 1 ? "file" : "files"}. You can leave this page; it is listed below until you download it.`)
    } catch (e) { setError(e instanceof Error ? e.message : "The download could not be made.") } finally { setBusy(false) }
  }
  return (
    <div ref={box} className="relative">
      <Button size="sm" variant="outline" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen((o) => !o)}>More</Button>
      {open && (
        // phone width: held to the screen's edges, since the button sits away from the right edge and a panel under it
        // ran off the left of a 390 px screen, taking "Blur pictures until opened" with it; wider: under the button
        <div role="dialog" aria-label="More for these files" className="fixed inset-x-4 top-24 z-30 flex max-h-[calc(100dvh-11rem)] flex-col gap-3 overflow-y-auto rounded-lg border bg-popover p-3 text-xs text-popover-foreground shadow-lg md:absolute md:inset-x-auto md:right-0 md:top-9 md:max-h-none md:w-[26rem] md:overflow-visible">
          <section className="flex flex-col gap-1">
            <label className="flex items-center gap-1.5 text-[13px]">
              <input type="checkbox" checked={blur.on} onChange={(e) => blur.choose(e.target.checked)} />
              Blur pictures until opened
            </label>
            {blur.caseDefault && <p className="text-muted-foreground">Case default: {blur.caseDefault.default_on ? "on" : "off"}. {blur.caseDefault.words}</p>}
            {blur.error && <p role="alert">{blur.error}</p>}
          </section>
          <section className="flex flex-col gap-1">
            <h3 className="text-[13px] font-semibold">Download the files shown</h3>
            {!plan && <Button size="sm" variant="outline" className="self-start" disabled={!total} onClick={() => void ask()}>
              {total ? `See the size of ${n(total)} ${total === 1 ? "file" : "files"}` : "No files to download"}
            </Button>}
            {plan && (plan.refusal ? <p role="alert">{plan.refusal}</p> : (
              <>
                <p>
                  {n(plan.count)} {plan.count === 1 ? "file" : "files"}, {sizeWords(plan.bytes)}, as a zip with a list of every file's hashes.
                  {plan.not_in_production ? ` ${n(plan.not_in_production)} the report names are not in it; the list says so.` : ""}
                </p>
                <div className="flex gap-1">
                  <Button size="sm" disabled={busy} onClick={() => void make()}>{busy ? "Starting the zip" : "Make the zip"}</Button>
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => setPlan(null)}>Cancel</Button>
                </div>
              </>
            ))}
            {note && <p role="status">{note}</p>}
            {error && <p role="alert">{error}</p>}
            <OriginalsJobs caseId={caseId} />
          </section>
          <section className="flex flex-col gap-1">
            <h3 className="text-[13px] font-semibold">Find pictures by what they show</h3>
            <ImageSearch caseId={caseId} blur={blur.on} onOpen={(uid) => { setOpen(false); onOpen(uid) }} />
          </section>
          <section className="flex flex-col gap-1">
            <h3 className="text-[13px] font-semibold">Read the words in all of them</h3>
            <BatchReading caseId={caseId} filter={filter} scopeWords="the pictures, video and audio shown" />
          </section>
        </div>
      )}
    </div>
  )
}
