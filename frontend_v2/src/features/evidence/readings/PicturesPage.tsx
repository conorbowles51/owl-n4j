import { useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { ArrowLeft, Film, Search } from "lucide-react"
import { Button } from "@/components/ui/button"
import { DocumentViewer } from "@/components/ui/document-viewer"
import { InfoTip } from "@/components/ui/info-tip"
import { Input } from "@/components/ui/input"
import { LoadingWords } from "@/components/ui/loading-spinner"
import { cn } from "@/lib/cn"
import { evidenceAPI } from "../api"
import { momentUrl } from "./reading.api"
import { clock } from "./reading"
import { picturesPath, useCopies, usePictures, usePictureStatus, type Asked, type CopyGroup } from "./pictures.api"

const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`

interface Shown { evidenceId: string; name: string; ms: number | null }

function Thumb({ evidenceId, name, ms, className }: Shown & { className?: string }) {
  return (
    <span className={cn("relative block overflow-hidden rounded-md bg-muted", className)}>
      <img src={momentUrl(evidenceId, ms ?? 0, 320)} alt="" loading="lazy" className="size-full object-contain" />
      {ms !== null && (
        <span className="absolute bottom-1 left-1 flex items-center gap-1 rounded bg-black/75 px-1 font-mono text-[11px] text-white">
          <Film className="size-3" aria-hidden="true" />{clock(ms)}
        </span>
      )}
      <span className="sr-only">{name}</span>
    </span>
  )
}

/** Pictures and video stills of a case, found by words or by a picture already in it, and copies of photographs. */
export default function PicturesPage() {
  const { id: caseId = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const q = params.get("q")?.trim() ?? ""
  const like = params.get("like")
  const ms = params.get("ms")
  const tab = params.get("show") === "copies" ? "copies" : "search"
  const [words, setWords] = useState(q)
  const status = usePictureStatus(caseId)
  const asked: Asked | null = tab !== "search" ? null : like ? { like, ...(ms ? { ms: Number(ms) } : {}) } : q.length >= 2 ? { q } : null
  const search = usePictures(caseId, asked)
  const copies = useCopies(caseId, tab === "copies")
  const [shown, setShown] = useState<Shown | null>(null)
  const first = search.data?.pages[0]
  const hits = search.data?.pages.flatMap((page) => page.results) ?? []
  const none = status.data?.pictures === 0

  return (
    <div className="h-full overflow-y-auto p-4" data-tour="pictures-page">
      <div className="mx-auto max-w-6xl space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Button asChild size="sm" variant="ghost"><Link to={`/cases/${encodeURIComponent(caseId)}/evidence`}><ArrowLeft className="size-4" />Evidence</Link></Button>
          <h1 className="text-lg font-semibold">Find pictures</h1>
          <InfoTip text="Every photograph and video still that has been processed is compared. Nothing leaves this installation, and faces are not recognised." />
        </div>
        <div className="flex gap-1 border-b" role="group" aria-label="What to look for">
          {([["search", "By words or likeness"], ["copies", "Copies"]] as const).map(([key, name]) => (
            <button key={key} type="button" aria-pressed={tab === key} data-tour={`pictures-${key}`}
              onClick={() => setParams(key === "copies" ? { show: "copies" } : q ? { q } : {})}
              className={cn("-mb-px border-b-2 px-3 py-2 text-sm", tab === key ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
              {name}
            </button>
          ))}
        </div>

        {none && <p className="text-sm text-muted-foreground">No pictures or videos in this case have been read for picture search yet. Process them first.</p>}
        {status.isError && <p role="alert" className="text-sm">Picture search could not be opened. <button type="button" className="underline" onClick={() => void status.refetch()}>Try again</button></p>}

        {tab === "search" && !none && (
          <>
            <form className="flex flex-wrap gap-2" onSubmit={(event) => { event.preventDefault(); if (words.trim().length >= 2) setParams({ q: words.trim() }) }}>
              <Input value={words} onChange={(event) => setWords(event.target.value)} maxLength={300} className="min-w-0 flex-1 basis-64" disabled={status.data?.by_words === false}
                aria-label="What the picture shows" placeholder="For example: a red car at night" data-tour="pictures-words" />
              <Button type="submit" disabledReason={status.data?.by_words === false ? "The picture readers are not set up on this installation." : "Write what the picture shows first."} disabled={words.trim().length < 2 || status.data?.by_words === false}><Search className="size-4" />Find</Button>
            </form>
            {status.data?.by_words === false && <p className="text-sm text-muted-foreground">Searching by words needs the picture readers, which are not set up on this installation. You can still find pictures like one you have open.</p>}
            {status.data && <p className="text-xs text-muted-foreground">{count(status.data.pictures, "picture and video still", "pictures and video stills")} from {count(status.data.files, "file")} can be searched.</p>}

            {like && (
              <div className="flex items-center gap-3 rounded-lg border p-3 text-sm">
                <Thumb evidenceId={like} name="The picture looked for" ms={first?.like_ms ?? (ms ? Number(ms) : null)} className="h-16 w-24 shrink-0" />
                <p>Pictures like this one, the closest first.</p>
              </div>
            )}
            {search.isLoading && <LoadingWords>Comparing the pictures of this case…</LoadingWords>}
            {search.isError && <p role="alert" className="text-sm text-destructive">{search.error.message}</p>}
            {first && (
              <>
                <p className="text-sm text-muted-foreground">
                  Closest first, as a model sees it. It does not know who anybody is, and the last ones may have nothing to do with what you asked.
                  {first.not_compared > 0 && ` ${count(first.not_compared, "picture was", "pictures were")} read by another model and not compared: process ${first.not_compared === 1 ? "it" : "them"} again to include ${first.not_compared === 1 ? "it" : "them"}.`}
                </p>
                <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4" aria-label="Pictures found">
                  {hits.map((hit) => (
                    <li key={hit.evidence_id} className="space-y-1 rounded-lg border bg-card p-2 text-xs">
                      <button type="button" className="block w-full rounded-md focus-visible:outline-2 focus-visible:outline-ring" aria-label={`Open ${hit.name}${hit.ms !== null ? ` at ${clock(hit.ms)}` : ""}`}
                        onClick={() => setShown({ evidenceId: hit.evidence_id, name: hit.name, ms: hit.ms })}>
                        <Thumb evidenceId={hit.evidence_id} name={hit.name} ms={hit.ms} className="aspect-video w-full" />
                      </button>
                      <p className="truncate font-medium" title={hit.name}>{hit.name}</p>
                      {hit.moments.length > 1 && (
                        <p className="flex flex-wrap gap-x-2 gap-y-1">
                          {hit.moments.filter((one) => one !== hit.ms).map((one) => (
                            <button key={one} type="button" className="font-mono tabular-nums underline underline-offset-2" aria-label={`Open ${hit.name} at ${clock(one)}`}
                              onClick={() => setShown({ evidenceId: hit.evidence_id, name: hit.name, ms: one })}>{clock(one)}</button>
                          ))}
                        </p>
                      )}
                      <Link className="text-muted-foreground underline underline-offset-2 hover:text-foreground" to={picturesPath(caseId, { evidenceId: hit.evidence_id, ms: hit.ms })}>More like this</Link>
                    </li>
                  ))}
                </ul>
                <div className="flex items-center gap-3 text-xs text-muted-foreground">
                  <span>Showing {hits.length} of {count(first.total, "file")}.</span>
                  {search.hasNextPage && <Button size="sm" variant="outline" disabled={search.isFetchingNextPage} onClick={() => void search.fetchNextPage()}>Show more</Button>}
                </div>
              </>
            )}
          </>
        )}

        {tab === "copies" && !none && (
          <>
            {copies.isLoading && <LoadingWords>Looking for copies among the photographs…</LoadingWords>}
            {copies.isError && <p role="alert" className="text-sm">The copies could not be looked for. <button type="button" className="underline" onClick={() => void copies.refetch()}>Try again</button></p>}
            {copies.data && (
              <>
                <p className="text-sm text-muted-foreground">
                  {count(copies.data.compared, "photograph")} compared{copies.data.clipped ? ". The case holds more: the rest were not compared" : ""}. {copies.data.groups.length ? `${count(copies.data.groups.length, "group")} of copies or near copies found. Nothing is merged.` : "No copies found."}
                </p>
                {copies.data.groups.map((group) => <Copies key={group.files.map((file) => file.evidence_id).join()} group={group} onOpen={setShown} />)}
              </>
            )}
          </>
        )}
      </div>
      <DocumentViewer
        caseId={caseId}
        evidenceId={shown?.evidenceId}
        open={!!shown}
        onOpenChange={(open) => !open && setShown(null)}
        documentUrl={shown ? evidenceAPI.getFileUrl(shown.evidenceId) : undefined}
        documentName={shown?.name}
        initialTime={shown?.ms != null ? shown.ms / 1000 : undefined}
        navigationKey={shown ? `${shown.evidenceId}:${shown.ms ?? ""}` : undefined}
      />
    </div>
  )
}

function Copies({ group, onOpen }: { group: CopyGroup; onOpen: (shown: Shown) => void }) {
  const name = (id: string) => group.files.find((file) => file.evidence_id === id)?.name ?? "A file"
  return (
    <section className="space-y-2 rounded-lg border bg-card p-3 text-sm" aria-label={`Copies of ${group.files[0].name}`}>
      <p className="font-medium">{group.same_bytes ? "The same file, more than once" : "Copies or near copies"}</p>
      <ul className="flex flex-wrap gap-2">
        {group.files.map((file) => (
          <li key={file.evidence_id} className="w-32 text-xs">
            <button type="button" className="block w-full rounded-md focus-visible:outline-2 focus-visible:outline-ring" aria-label={`Open ${file.name}`} onClick={() => onOpen({ evidenceId: file.evidence_id, name: file.name, ms: null })}>
              <Thumb evidenceId={file.evidence_id} name={file.name} ms={null} className="aspect-square w-full" />
            </button>
            <p className="truncate" title={file.name}>{file.name}</p>
          </li>
        ))}
      </ul>
      {group.differ.length > 0 && (
        <div className="rounded-md border border-status-warning/40 bg-status-warning-soft p-2 text-xs">
          <p className="font-medium">Their own data does not agree</p>
          {group.differ.map((field) => (
            <p key={field.name} className="break-words">{field.name}: {field.values.map((value) => `${name(value.evidence_id)} states ${value.printed ?? "nothing"}`).join("; ")}.</p>
          ))}
        </div>
      )}
    </section>
  )
}
