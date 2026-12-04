import { useQuery } from "@tanstack/react-query"
import { X } from "lucide-react"
import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { failureText, getThreadFiles, type StreamFilter, type ThreadFile } from "@/features/phones/api"
import { formatWhen } from "@/features/phones/common"
import { InlineAttachment } from "@/features/phones/components/InlineAttachment"
import { attachmentKind, contentHref, thumbnailHref } from "@/features/phones/lib/chat-side"
import { labelText } from "@/features/phones/lib/labels"
import { fmt } from "@/features/phones/ui/count-sentence"
import { fileTab, missingWords, sizeWords, TAB_WORDS, type FileTab } from "./chat-files-words"

/**
 * A chat's files beside the conversation (pd-chat C, the Files design): pictures and video, audio and voice notes, and
 * documents in tabs; the chosen picture large with who sent it, when, when and where it was taken (from the picture's
 * own data), its record, Download and Add to the case. Choosing a file scrolls the chat to the message that sent it,
 * and the reader never leaves the conversation. A file the report names but does not hold is listed once, plainly,
 * and never beside a file that is shown.
 */
export function ChatFiles({ caseId, filter, threadKey, zone, chosen, onChoose, onClose, onOpenRecord, addTo }: {
  caseId: string
  filter: StreamFilter
  threadKey: string
  zone: string
  chosen: string | null
  onChoose: (f: ThreadFile) => void
  onClose: () => void
  onOpenRecord: (recordUid: string) => void
  addTo: (f: ThreadFile) => React.ReactNode
}) {
  const q = useQuery({ queryKey: ["phone-thread-files", filter, threadKey], queryFn: () => getThreadFiles(filter, threadKey), staleTime: 30_000 })
  const items = useMemo(() => q.data?.items ?? [], [q.data])
  const byTab = useMemo(() => {
    const out: Record<FileTab, ThreadFile[]> = { pictures: [], audio: [], documents: [] }
    for (const f of items) out[fileTab(f)].push(f)
    return out
  }, [items])
  const chosenItem = items.find((f) => f.file_uid && f.file_uid === chosen) ?? null
  const [tab, setTab] = useState<FileTab | null>(null)
  const shownTab: FileTab = tab ?? (chosenItem ? fileTab(chosenItem) : byTab.pictures.length || !items.length ? "pictures" : byTab.audio.length ? "audio" : "documents")
  const list = byTab[shownTab]
  const picture = shownTab === "pictures" ? (chosenItem && fileTab(chosenItem) === "pictures" ? chosenItem : list.find((f) => f.file_uid) ?? null) : null
  const [larger, setLarger] = useState(false)
  return (
    <aside aria-label="Files in this chat" className="flex w-[420px] max-w-full shrink-0 flex-col border-l bg-card max-md:fixed max-md:inset-0 max-md:z-40 max-md:w-full" data-testid="chat-files">
      <div className="flex items-center justify-between gap-2 border-b px-4 py-2">
        <h2 className="text-sm font-semibold">Files in this chat{q.data ? ` · ${fmt(items.length)}` : ""}</h2>
        <Button size="icon" variant="ghost" className="size-9" aria-label="Close the files" onClick={onClose}>
          <X className="size-4" aria-hidden />
        </Button>
      </div>
      <div role="tablist" aria-label="Kind of file" className="flex gap-4 border-b px-4">
        {(Object.keys(TAB_WORDS) as FileTab[]).map((k) => (
          <button key={k} type="button" role="tab" aria-selected={shownTab === k} onClick={() => setTab(k)}
            className="border-b-2 border-transparent py-2.5 text-sm text-muted-foreground aria-selected:border-foreground aria-selected:font-medium aria-selected:text-foreground">
            {TAB_WORDS[k]} {q.data ? fmt(byTab[k].length) : ""}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-4 text-sm">
        {q.isPending && <p role="status" className="text-muted-foreground">Loading this chat's files.</p>}
        {q.isError && (
          <p role="alert">
            {failureText(q.error, "This chat's files could not be loaded.")}{" "}
            <Button size="sm" variant="outline" onClick={() => void q.refetch()}>Try again</Button>
          </p>
        )}
        {q.data && !q.data.complete && (
          <p role="status" className="mb-3 text-xs">Showing the files of the first {fmt(q.data.messages_shown)} messages that carry one. Use Pictures, video and audio for the rest.</p>
        )}
        {q.data && list.length === 0 && <p className="text-muted-foreground">This chat has no {TAB_WORDS[shownTab].toLowerCase()}.</p>}
        {picture && picture.file_uid && (
          <div className="mb-4 flex flex-col gap-3" data-testid="chosen-picture">
            {attachmentKind(picture) === "video" ? (
              <InlineAttachment caseId={caseId} attachment={{ ...picture, mechanism: "" }} />
            ) : (
              <button type="button" className="flex max-h-80 items-center justify-center overflow-hidden rounded-lg border bg-muted" onClick={() => setLarger(true)} aria-label={`${picture.filename ?? "The picture"}, shown large. Open it larger`}>
                <img src={contentHref(caseId, picture.file_uid)} alt={picture.filename ?? "A picture from this chat"} className="max-h-80 w-full object-contain" />
              </button>
            )}
            <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-[13px]">
              <dt className="text-muted-foreground">Sent</dt>
              <dd>by {picture.from ? labelText(picture.from) : "a sender the report does not record"}, {formatWhen(picture.time.instant, zone)}</dd>
              {(picture.taken?.time || picture.taken?.place) && (
                <>
                  <dt className="text-muted-foreground">Taken</dt>
                  <dd>{[picture.taken?.time, picture.taken?.place ? `at ${picture.taken.place}` : null].filter(Boolean).join(", ")}, from the picture's own data</dd>
                </>
              )}
              <dt className="text-muted-foreground">File</dt>
              <dd className="break-all">
                {picture.filename ?? "Not named in the report"}{sizeWords(picture.size) ? ` · ${sizeWords(picture.size)}` : ""} ·{" "}
                <button type="button" className="text-primary underline-offset-2 hover:underline" onClick={() => onOpenRecord(picture.record_uid)}>its record</button>
              </dd>
            </dl>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" asChild><a href={contentHref(caseId, picture.file_uid)} download={picture.filename ?? true}>Download the picture</a></Button>
              {addTo(picture)}
              <Button size="sm" variant="outline" onClick={() => setLarger(true)}>Larger</Button>
            </div>
            <Dialog open={larger} onOpenChange={setLarger}>
              <DialogContent className="max-w-[min(96vw,1200px)]">
                <DialogHeader>
                  <DialogTitle className="break-all">{picture.filename ?? "A picture from this chat"}</DialogTitle>
                  <DialogDescription>The picture as it is in the extraction.</DialogDescription>
                </DialogHeader>
                <img src={contentHref(caseId, picture.file_uid)} alt={picture.filename ?? "A picture from this chat"} className="max-h-[75vh] w-full object-contain" />
              </DialogContent>
            </Dialog>
          </div>
        )}
        {shownTab === "pictures" ? (
          <div className="grid grid-cols-3 gap-2">
            {list.map((f, i) => f.file_uid ? (
              <button key={`${f.event_uid}:${f.file_uid}`} type="button" onClick={() => onChoose(f)} aria-pressed={picture?.file_uid === f.file_uid}
                aria-label={`Picture sent ${formatWhen(f.time.instant, zone)}. Show it and its message`}
                className="flex aspect-square flex-col overflow-hidden rounded-md border bg-muted text-xs aria-pressed:ring-2 aria-pressed:ring-primary">
                <img src={thumbnailHref(caseId, f.file_uid)} alt="" loading="lazy" decoding="async" className="min-h-0 flex-1 object-cover" />
                <span className="px-1 py-0.5 text-muted-foreground">{f.time.instant ? formatWhen(f.time.instant, zone).split(",")[0].slice(4) : "No date"}</span>
              </button>
            ) : (
              <MissingItem key={`${f.event_uid}:m${i}`} f={f} onChoose={onChoose} className="col-span-3" />
            ))}
          </div>
        ) : (
          <ul className="flex flex-col gap-3">
            {list.map((f, i) => (
              <li key={`${f.event_uid}:${f.file_uid ?? `m${i}`}`} className="rounded-md border p-2">
                {f.file_uid ? (
                  <>
                    <InlineAttachment caseId={caseId} attachment={{ ...f, mechanism: "" }} withTranscript />
                    <button type="button" className="mt-1 text-xs text-primary underline-offset-2 hover:underline" onClick={() => onChoose(f)}>
                      Sent by {f.from ? labelText(f.from) : "an unrecorded sender"}, {formatWhen(f.time.instant, zone)}. Show its message
                    </button>
                  </>
                ) : (
                  <MissingItem f={f} onChoose={onChoose} />
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </aside>
  )
}

function MissingItem({ f, onChoose, className }: { f: ThreadFile; onChoose: (f: ThreadFile) => void; className?: string }) {
  return (
    <div className={`rounded-md border border-dashed p-2 text-xs ${className ?? ""}`} data-testid="file-missing">
      <p>{missingWords(f)}</p>
      <button type="button" className="mt-1 text-primary underline-offset-2 hover:underline" onClick={() => onChoose(f)}>Show its message</button>
    </div>
  )
}
