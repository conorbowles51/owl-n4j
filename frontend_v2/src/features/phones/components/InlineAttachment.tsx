import { useRef, useState } from "react"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { FILE_OUTCOME_BADGE } from "../lib/badges"
import { attachmentKind, contentHref, entryHref, thumbnailHref } from "../lib/chat-side"
import { MediaPlayer } from "../media/MediaPlayer"
import { useMediaBlur } from "../media/use-media-blur"
import { useShownPictures } from "../media/shown-pictures"
import { Button } from "@/components/ui/button"
import type { StreamRow } from "../schemas"
import { VoiceTranscript } from "./VoiceTranscript"

type Attachment = StreamRow["attachments"][number]

/**
 * One attachment inside a message (lx-chatreader C): a picture as a thumbnail that opens large and downloads; a
 * voice note, other sound or a video playing in place, falling back to a copy made on this server when the browser
 * cannot play the original (the original stays downloadable); any other file opens or downloads. A file the report
 * names but the extraction lacks says so. Nothing is fetched until the message is on screen, and sound or video
 * only when Play is pressed.
 */
export function InlineAttachment({ caseId, attachment, onOpenPicture, withTranscript }: {
  caseId: string
  attachment: Attachment
  /** The chat's files panel: a picture opens beside the chat instead of over it (pd-chat C). */
  onOpenPicture?: (fileUid: string) => void
  /** Show "What is said" under a voice note (pd-chat B). */
  withTranscript?: boolean
}) {
  const name = attachment.filename ?? "File not named in the report"
  const outcome = attachment.verification ? FILE_OUTCOME_BADGE[attachment.verification] ?? null : null
  if (!attachment.file_uid && attachment.verification === "in_folders" && attachment.entry)
    return <FolderEntry caseId={caseId} attachment={attachment} entry={attachment.entry} name={name} />
  if (attachment.absence) return <Absent attachment={attachment} name={name} />
  if (!attachment.file_uid && attachment.verification === "record_only") return <RecordOnly attachment={attachment} />
  if (!attachment.file_uid) {
    return (
      <p className="rounded border border-dashed px-2 py-1 text-xs" data-testid="attachment-missing">
        {attachment.verification === "missing"
          ? `The message had a file attached (${name}), but that file is not in the extraction.`
          : attachment.verification === "in_folders"
            ? `The message names a file (${name}). A file at that path is in the production's folders, but the report's list of files does not include it, so it cannot be shown here.`
            : `The message names a file (${name}), but the report does not include it.`}
      </p>
    )
  }
  const kind = attachmentKind(attachment)
  return (
    <div className="flex flex-col gap-1" data-testid={`attachment-${kind}`}>
      {kind === "image" ? (
        <PictureThumb caseId={caseId} fileUid={attachment.file_uid} name={name} onOpen={onOpenPicture} />
      ) : kind === "audio" || kind === "video" ? (
        <PlayWithWords caseId={caseId} fileUid={attachment.file_uid} name={name} kind={kind} withTranscript={!!withTranscript} />
      ) : (
        <span className="flex flex-wrap items-center gap-2 text-xs">
          <span className="break-all">{name}</span>
          <a className="underline underline-offset-2" href={contentHref(caseId, attachment.file_uid)} target="_blank" rel="noopener">
            Open
          </a>
          <a className="underline underline-offset-2" href={contentHref(caseId, attachment.file_uid)} download={attachment.filename ?? true}>
            Download
          </a>
        </span>
      )}
      {outcome && <span className="text-xs text-status-deleted">{outcome}</span>}
    </div>
  )
}

/** An attachment with no file to show, said plainly from the report's own fields (the call notes of 13 Dec): deleted
 * on the phone, not in the report, or a file the report includes that Loupe did not read, which is Loupe's fault. */
function Absent({ attachment, name }: { attachment: Attachment; name: string }) {
  const a = attachment.absence!
  return (
    <p className={`rounded border border-dashed px-2 py-1 text-xs ${a.kind === "not_read" ? "border-status-error text-status-error" : ""}`}
      data-testid="attachment-missing" data-absence={a.kind}>
      <span className="font-semibold">{a.label}.</span> {attachment.filename || attachment.category ? `${name}. ` : ""}{a.words}
    </p>
  )
}

function PictureThumb({ caseId, fileUid, name, onOpen }: { caseId: string; fileUid: string; name: string; onOpen?: (fileUid: string) => void }) {
  // The browser loads the small preview itself (lazily, decoded off the main thread, kept in its cache for five
  // minutes by the server), so scrolling past many pictures stays smooth. Measured live (2 Dec) on a 6,920-message
  // thread: fetching each preview by script made the chat scroll about three times slower than without pictures.
  const [open, setOpen] = useState(false)
  const [failed, setFailed] = useState(false)
  const [bigFailed, setBigFailed] = useState(false)
  // Where the person's blur setting for the case is on, the picture stays blurred until they press it (03 section 8.3).
  const blur = useMediaBlur(caseId)
  const pictures = useShownPictures(caseId)
  const hidden = blur.on && !pictures.isShown(fileUid)
  return (
    <>
      <button
        type="button"
        className="relative flex h-40 w-40 max-w-full items-center justify-center overflow-hidden rounded border bg-muted text-xs"
        onClick={(e) => {
          e.stopPropagation()
          if (hidden) pictures.show(fileUid)
          else if (onOpen) onOpen(fileUid)
          else setOpen(true)
        }}
        aria-label={hidden ? `Show the blurred picture ${name}` : onOpen ? `Show the picture ${name} beside the chat` : `Open the picture ${name}`}
        data-blurred={hidden || undefined}
      >
        {failed ? (
          <span className="px-2">No preview could be shown. Open it to try the original.</span>
        ) : (
          <img src={thumbnailHref(caseId, fileUid)} alt={name} loading="lazy" decoding="async" className={`h-full w-full object-contain ${hidden ? "blur-md" : ""}`} onError={() => setFailed(true)} />
        )}
        {hidden && !failed && <span className="absolute inset-x-0 bottom-0 bg-background/80 px-1 py-0.5 text-center">Blurred. Press to show it.</span>}
      </button>
      {blur.on && !hidden && (
        <Button type="button" size="sm" variant="outline" className="mt-1 min-h-11 px-3" aria-label={`Blur ${name} again`}
          onClick={(e) => { e.stopPropagation(); pictures.blur(fileUid) }}>
          Blur again
        </Button>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[min(96vw,1200px)]">
          <DialogHeader>
            <DialogTitle className="break-all">{name}</DialogTitle>
            <DialogDescription>The picture as it is in the extraction.</DialogDescription>
          </DialogHeader>
          {bigFailed ? (
            <p role="alert">This picture could not be shown. Download it to open it on this computer.</p>
          ) : (
            <img src={contentHref(caseId, fileUid)} alt={name} className="max-h-[75vh] w-full object-contain" onError={() => setBigFailed(true)} />
          )}
          <a className="text-sm underline underline-offset-2" href={contentHref(caseId, fileUid)} download={name}>
            Download the picture
          </a>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** A voice note and what is said in it: the words follow the player, so the line being spoken is marked (pd-chat). */
function PlayWithWords({ caseId, fileUid, name, kind, withTranscript }: { caseId: string; fileUid: string; name: string; kind: "audio" | "video"; withTranscript: boolean }) {
  const box = useRef<HTMLDivElement>(null)
  return (
    <div ref={box} className="flex flex-col gap-1">
      <PlayInPlace caseId={caseId} fileUid={fileUid} name={name} kind={kind} />
      {withTranscript && kind === "audio" && <VoiceTranscript caseId={caseId} fileUid={fileUid} player={box} />}
    </div>
  )
}

function PlayInPlace({ caseId, fileUid, name, kind }: { caseId: string; fileUid: string; name: string; kind: "audio" | "video" }) {
  // The player reads the original straight from the server (sent in byte ranges, so it can be skipped through), and
  // nothing is fetched until play is pressed. When the browser cannot play it, the player asks for the copy made on
  // this server, says so, and starts it, since the person already pressed play.
  const original = { url: contentHref(caseId, fileUid), type: kind === "audio" ? "audio/ogg" : "video/mp4" }
  return (
    <div className="flex flex-col gap-1 text-xs" onClick={(e) => e.stopPropagation()}>
      <MediaPlayer caseId={caseId} fileUid={fileUid} original={original} preload="none" autoPlay label={`${kind === "audio" ? "Listen to" : "Watch"} ${name}`} />
      <span className="flex flex-wrap items-center gap-2">
        <span className="break-all text-muted-foreground">{name}</span>
        <a className="underline underline-offset-2" href={contentHref(caseId, fileUid)} download={name}>
          Download
        </a>
      </span>
    </div>
  )
}

/** An attachment the report records with no file at all: what it was, its name, and the web address the report
 * gives, as text (the address is evidence; it is not opened from here). */
function RecordOnly({ attachment }: { attachment: Attachment }) {
  const what = (attachment.category ?? "").toLowerCase().includes("sticker")
    ? "a sticker"
    : { image: "a picture", audio: "a sound recording", video: "a video", file: "a file" }[attachmentKind(attachment)]
  return (
    <div className="rounded border border-dashed px-2 py-1 text-xs" data-testid="attachment-record-only">
      <p>
        {`The report records ${what}${attachment.filename ? ` (${attachment.filename})` : ""} but holds no copy of the file.`}
        {attachment.url ? " It gives only where the file was online:" : ""}
      </p>
      {attachment.url && <p className="select-all break-all font-mono text-muted-foreground">{attachment.url}</p>}
    </div>
  )
}

/** A file the message names that the production's folders hold but the report's list of files does not: shown from
 * the folders, with that said under it, since the report does not vouch for it. */
function FolderEntry({ caseId, attachment, entry, name }: {
  caseId: string
  attachment: Attachment
  entry: { extraction_id: string; relpath: string }
  name: string
}) {
  const kind = attachmentKind(attachment)
  const href = entryHref(caseId, entry)
  const [failed, setFailed] = useState(false)
  const blur = useMediaBlur(caseId)
  const [revealed, setRevealed] = useState(false)
  const hidden = blur.on && !revealed
  return (
    <div className="flex flex-col gap-1 text-xs" data-testid={`attachment-folder-${kind}`} onClick={(e) => e.stopPropagation()}>
      {kind === "image" && !failed ? (
        <button
          type="button"
          className="relative flex h-40 w-40 max-w-full items-center justify-center overflow-hidden rounded border bg-muted"
          aria-label={hidden ? `Show the blurred picture ${name}` : `Open the picture ${name}`}
          onClick={() => (hidden ? setRevealed(true) : window.open(href, "_blank", "noopener"))}
        >
          <img src={entryHref(caseId, entry, true)} alt={name} loading="lazy" decoding="async" className={`h-full w-full object-contain ${hidden ? "blur-md" : ""}`} onError={() => setFailed(true)} />
          {hidden && <span className="absolute inset-x-0 bottom-0 bg-background/80 px-1 py-0.5 text-center">Blurred. Press to show it.</span>}
        </button>
      ) : kind === "audio" ? (
        <audio controls preload="none" src={href} aria-label={`Listen to ${name}`} className="max-w-full" />
      ) : kind === "video" ? (
        <video controls preload="none" src={href} aria-label={`Watch ${name}`} className="max-h-60 max-w-full" />
      ) : null}
      <span className="flex flex-wrap items-center gap-2">
        <span className="break-all">{name}</span>
        <a className="underline underline-offset-2" href={href} target="_blank" rel="noopener">
          Open
        </a>
        <a className="underline underline-offset-2" href={href} download={name}>
          Download
        </a>
      </span>
      <span className="text-muted-foreground">From the production's folders. The report's list of files does not include it.</span>
    </div>
  )
}
