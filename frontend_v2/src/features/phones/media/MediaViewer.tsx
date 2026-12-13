import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { Link } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { CollectBar } from "@/features/pattern/components/CollectBar"
import { ReadByLoupe, formatWhen, useViewZone } from "../common"
import { getDerivedTexts, getMediaDetail, mediaObjectUrl } from "../api"
import { MediaPlayer } from "./MediaPlayer"
import { DerivedTexts } from "./MediaReadings"
import { sizeWords, useArrowKeys } from "./media-tools"
import { useObjectUrl } from "./use-object-url"
import { chatPath, readingOf, whereFromWords } from "./media-words"

function WordsIn({ caseId, fileUid, category, filename }: { caseId: string; fileUid: string; category: string | null; filename: string | null }) {
  const q = useQuery({ queryKey: ["phone-media-derived", caseId, fileUid], queryFn: () => getDerivedTexts(caseId, fileUid) })
  const done = (q.data?.items ?? []).filter((x) => x.state === "done" && (x.in_use ?? true))
  const said = category === "Audio" || category === "Video"
  return (
    <div className="flex flex-col gap-1.5 rounded-lg border bg-muted/30 px-3 py-2.5">
      {done.length ? done.map((x) => {
        const r = readingOf(x)
        return (
          <div key={x.id} className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold">{x.kind === "transcript" ? "Words said in it" : "Words in the picture"}</span>
              {r ? <ReadByLoupe reading={r} /> : <span className="text-xs text-muted-foreground">Corrected by {x.corrected_by ?? "a person"}</span>}
            </div>
            <p className="whitespace-pre-wrap text-sm">{(x.effective_text ?? x.text ?? "").trim() || (x.kind === "transcript" ? "No words were heard in it." : "No words were found in it.")}</p>
            {x.corrected_text != null && x.text != null && (
              <p className="text-xs text-muted-foreground">As Loupe read it: <span className="italic">{x.text}</span></p>
            )}
          </div>
        )
      }) : (
        <p className="text-xs text-muted-foreground">{said ? "No one has had the words in it written out yet." : "No one has had the words in it read yet."}</p>
      )}
      <details className="text-xs">
        <summary className="cursor-pointer text-muted-foreground">{done.length ? "Check, correct or translate" : said ? "Write out the words said" : "Read the words in it"}</summary>
        <div className="pt-2"><DerivedTexts caseId={caseId} fileUid={fileUid} category={category} filename={filename} /></div>
      </details>
    </div>
  )
}

/** Download the original as it is in the report: the bytes shown, or fetched when the panel has not loaded them. */
function DownloadOriginal({ caseId, fileUid, name, shown }: { caseId: string; fileUid: string; name: string; shown: { url: string } | null }) {
  const [error, setError] = useState<string | null>(null)
  const save = (url: string) => {
    const a = document.createElement("a")
    a.href = url
    a.download = name
    document.body.appendChild(a)
    a.click()
    a.remove()
  }
  const go = async () => {
    setError(null)
    if (shown) return save(shown.url)
    try {
      const r = await mediaObjectUrl(caseId, fileUid, undefined, "content")
      save(r.url)
      setTimeout(() => URL.revokeObjectURL(r.url), 60_000)
    } catch (e) {
      setError(e instanceof Error ? e.message : "The original could not be downloaded.")
    }
  }
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => void go()}>Download</Button>
      {error && <p role="alert" className="basis-full text-xs">{error}</p>}
    </>
  )
}

/**
 * The chosen picture, video or voice note (pd-media; also pd-chat's files panel): shown large or played, where it came
 * from, when and where its own data says it was taken, its record, the words in it with "Read by Loupe", and Show it
 * in the chat, Download and Add to the case.
 */
/** "Blur it again": one press, a 44 px target, over the corner of what it blurs. */
export function BlurAgain({ name, onBlur, className }: { name: string; onBlur: () => void; className?: string }) {
  return (
    <Button type="button" size="sm" variant="secondary" onClick={onBlur} aria-label={`Blur ${name} again`}
      className={className ?? "absolute right-2 top-2 min-h-11 min-w-11 px-3 shadow"}>
      Blur again
    </Button>
  )
}

export function MediaViewer({ caseId, fileUid, inChat = false, onShowInChat, onClose, onPrev = null, onNext = null, blurred = false, onReveal, onBlur }: {
  caseId: string
  fileUid: string
  /** Inside the conversation with no way to point at the message: no Show it in the chat. */
  inChat?: boolean
  /** Inside the conversation: Show it in the chat calls this with the carrying message's record (pd-chat scrolls to it). */
  onShowInChat?: (messageRecordUid: string) => void
  onClose?: () => void
  onPrev?: (() => void) | null
  onNext?: (() => void) | null
  /** The case blurs pictures until opened: the large view stays blurred until the person reveals it. */
  blurred?: boolean
  onReveal?: () => void
  /** Blurs the shown picture or video again; offered while it shows and the person's blur setting is on. */
  onBlur?: () => void
}) {
  const { zone } = useViewZone(caseId)
  useArrowKeys(!!(onPrev || onNext), onPrev, onNext)
  const d = useQuery({ queryKey: ["phone-media-detail", caseId, fileUid], queryFn: () => getMediaDetail(caseId, fileUid) })
  const x = d.data
  const file = useObjectUrl(caseId, fileUid, !!x && !x.missing)
  const name = x?.filename ?? (x?.local_path ?? "").replace(/\\/g, "/").split("/").pop() ?? "file"
  const shown = file && "url" in file ? file : null
  const first = x?.messages[0]
  return (
    <aside aria-label="Chosen file" className="flex w-full flex-col gap-3 overflow-auto p-4 text-sm">
      {(onClose || onPrev || onNext) && (
        <div className="flex items-center justify-end gap-1">
          {(onPrev || onNext) && (
            <>
              <Button size="sm" variant="ghost" disabled={!onPrev} onClick={() => onPrev?.()} aria-keyshortcuts="ArrowLeft">Previous</Button>
              <Button size="sm" variant="ghost" disabled={!onNext} onClick={() => onNext?.()} aria-keyshortcuts="ArrowRight">Next</Button>
            </>
          )}
          {onClose && <Button size="sm" variant="ghost" onClick={onClose}>Close</Button>}
        </div>
      )}
      {d.isLoading && <p role="status">Loading the file.</p>}
      {d.isError && <p role="alert">This file could not be loaded. Try again, or open it from its message.</p>}
      {x && (
        <>
          {/* shrink-0: in the scrolling column the frame shrank to 160 px and cut a taller picture top and bottom (390 px
              screen: 85 of 245 px), with Blur again above the cut, under Close */}
          <div className="flex min-h-40 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-muted" data-testid="media-frame">
            {x.missing ? (
              <p role="note" className="p-4 text-center text-xs">{x.missing_words}</p>
            ) : shown ? (
              shown.type.startsWith("image/") ? (
                <div className="relative w-full">
                  <button type="button" className="relative w-full" onClick={blurred ? onReveal : undefined} aria-label={blurred ? `Show ${name}` : undefined} disabled={!blurred}>
                    <img src={shown.url} alt={`${name}, shown large`} className={`max-h-80 min-h-24 w-full object-contain ${blurred ? "blur-xl" : ""}`} />
                    {blurred && <span className="absolute inset-0 flex items-center justify-center text-xs font-medium">Blurred for this case. Press to show it.</span>}
                  </button>
                  {!blurred && onBlur && <BlurAgain name={name} onBlur={onBlur} />}
                </div>
              ) : shown.type.startsWith("video/") ? (
                <div className="relative w-full p-2">
                  {blurred ? (
                    // a blurred video does not play: its first frame could show what the blur hides
                    <button type="button" onClick={onReveal} aria-label={`Show ${name}`}
                      className="flex min-h-40 w-full items-center justify-center rounded bg-muted text-xs font-medium">
                      Video blurred for this case. Press to show it.
                    </button>
                  ) : (
                    <>
                      <MediaPlayer caseId={caseId} fileUid={fileUid} original={shown} label={`Play ${name}`} />
                      {onBlur && <BlurAgain name={name} onBlur={onBlur} />}
                    </>
                  )}
                </div>
              ) : shown.type.startsWith("audio/") ? (
                <div className="w-full p-2"><MediaPlayer caseId={caseId} fileUid={fileUid} original={shown} label={`Play ${name}`} /></div>
              ) : (
                <p className="p-4 text-center text-xs">This kind of file cannot be shown here. Download it to open it on this computer.</p>
              )
            ) : file && "error" in file ? (
              <p role="alert" className="p-4 text-center text-xs">{file.error}</p>
            ) : (
              <p role="status" className="p-4 text-xs text-muted-foreground">Loading the file.</p>
            )}
          </div>
          <dl className="grid grid-cols-[5.5rem_1fr] gap-x-2.5 gap-y-1.5 text-[13px]">
            <dt className="text-muted-foreground">Where from</dt>
            <dd>{whereFromWords(x, zone)}</dd>
            {x.taken ? (
              <>
                <dt className="text-muted-foreground">Taken</dt>
                <dd>{x.taken.words ?? x.taken.text}, {x.taken.basis_words}</dd>
              </>
            ) : x.made_at ? (
              <>
                <dt className="text-muted-foreground">On the phone</dt>
                <dd>Saved {formatWhen(x.made_at, zone)}, by the phone's file record</dd>
              </>
            ) : null}
            {x.position && (
              <>
                <dt className="text-muted-foreground">Where</dt>
                <dd>{x.position.words}</dd>
              </>
            )}
            <dt className="text-muted-foreground">File</dt>
            <dd>
              <span className="break-all font-mono text-xs">{name}</span>
              {x.size != null ? ` · ${sizeWords(x.size)}` : ""}
              {x.deleted_state && x.deleted_state !== "Intact" ? ` · ${x.deleted_state === "Trash" ? "in the deleted items" : "deleted on the phone, recovered"}` : ""}
            </dd>
          </dl>
          <details className="text-xs">
            <summary className="cursor-pointer text-muted-foreground">Its record</summary>
            <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5">
              <dt className="text-muted-foreground">On the phone</dt><dd className="break-all font-mono">{x.device_path ?? "No path given in the report"}</dd>
              <dt className="text-muted-foreground">In the report</dt><dd className="break-all font-mono">{x.local_path ?? "No path given in the report"}</dd>
              <dt className="text-muted-foreground">Checked</dt><dd>{x.verification_words}</dd>
              {Object.entries(x.hashes).filter(([k, v]) => v && k !== "basis").map(([k, v]) => (
                <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="break-all font-mono">{v}</dd></div>
              ))}
            </dl>
            {x.messages.length > 0 && (
              <ul className="mt-1 flex flex-col gap-0.5">
                {x.messages.map((m) => (
                  <li key={m.record_uid}>
                    <Link className="underline" to={chatPath(caseId, x.extraction_id, m.message_record_uid)}>
                      {m.kind === "call" ? "The call" : "The message"}{m.instant ? `, ${formatWhen(m.instant, zone)}` : ""}
                    </Link>
                    <span className="text-muted-foreground"> (found by {m.mechanism_words})</span>
                  </li>
                ))}
              </ul>
            )}
          </details>
          {!x.missing && <WordsIn caseId={caseId} fileUid={fileUid} category={x.category} filename={name} />}
          <div className="flex flex-wrap items-center gap-2">
            {first && onShowInChat ? (
              <Button size="sm" onClick={() => onShowInChat(first.message_record_uid)}>Show it in the chat</Button>
            ) : !inChat && first ? (
              <Button asChild size="sm"><Link to={chatPath(caseId, x.extraction_id, first.message_record_uid)}>Show it in the chat</Link></Button>
            ) : null}
            {!x.missing && <DownloadOriginal caseId={caseId} fileUid={fileUid} name={name} shown={shown} />}
            <CollectBar caseId={caseId} noun="file" origin="phone-media"
              links={[{ target_type: "phone_file" as const, target_id: fileUid, label: name, source_anchor: { kind: "phone_file", file_uid: fileUid } }]} />
          </div>
        </>
      )}
    </aside>
  )
}
