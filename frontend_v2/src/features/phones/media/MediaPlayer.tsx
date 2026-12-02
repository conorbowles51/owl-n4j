import { useState } from "react"
import { useObjectUrl } from "./use-object-url"

export const CONVERTED_WORDS = "Playing a converted copy. The original file is unchanged."

/** Plays a phone audio or video file. When the browser cannot play the original (an error, or a video that loads
 * with no picture: 03 20.5 measured H.263, MPEG-4 Part 2 and HEVC playing sound only), it asks once for a
 * converted copy made on the server and says so; the original stays the one saved and hashed. */
export function MediaPlayer({ caseId, fileUid, original, autoPlay = false, preload, label }: {
  caseId: string
  fileUid: string
  original: { url: string; type: string }
  autoPlay?: boolean
  /** "none": nothing is fetched until the person presses play (a conversation with many voice notes). */
  preload?: "none" | "metadata" | "auto"
  label?: string
}) {
  const [wantConverted, setWantConverted] = useState(false)
  const [copyFailed, setCopyFailed] = useState(false)
  const converted = useObjectUrl(caseId, fileUid, wantConverted, "converted")
  const shown = wantConverted && converted && "url" in converted ? converted : wantConverted ? null : original
  const fallBack = () => setWantConverted(true)
  const isVideo = (shown ?? original).type.startsWith("video/")
  return (
    <div className="flex flex-col gap-1">
      {shown ? (
        isVideo ? (
          <video
            key={shown.url}
            src={shown.url}
            controls
            autoPlay={autoPlay && shown !== original}
            preload={preload}
            aria-label={label}
            className="max-h-80"
            onError={shown === original ? fallBack : () => setCopyFailed(true)}
            onLoadedData={shown === original ? (e) => { if (e.currentTarget.videoWidth === 0) fallBack() } : undefined}
          />
        ) : (
          <audio key={shown.url} src={shown.url} controls autoPlay={autoPlay && shown !== original} preload={preload} aria-label={label} onError={shown === original ? fallBack : () => setCopyFailed(true)} />
        )
      ) : converted && "error" in converted ? (
        <p role="alert">This browser cannot play the original. {converted.error}</p>
      ) : (
        <p role="status">This browser cannot play the original; making a converted copy.</p>
      )}
      {shown && shown !== original && !copyFailed && <p role="note">{CONVERTED_WORDS}</p>}
      {copyFailed && <p role="alert">This browser could not play this file or the copy made of it. Save the original to play it on this computer.</p>}
      {wantConverted && <a className="underline" href={original.url} download>Save the original</a>}
    </div>
  )
}
