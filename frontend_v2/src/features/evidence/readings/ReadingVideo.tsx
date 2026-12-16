import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Maximize, Pause, Play, Volume2, VolumeX } from "lucide-react"
import { Button } from "@/components/ui/button"
import { LoadingWords } from "@/components/ui/loading-spinner"
import { momentUrl, useReading } from "./reading.api"
import { boxesAt, boxOf, clock, momentOf } from "./reading"
import { BoxSwitches, ReadingBoxes } from "./ReadingBoxes"
import { MoreLikeThis } from "./MoreLikeThis"
import { ItemCard } from "./ItemCard"
import { ReadingRail } from "./ReadingRail"
import { useChosen } from "./use-chosen"

interface Props {
  evidenceId: string
  caseId?: string
  url: string
  name?: string
  /** seconds from the start */
  initialTime?: number
}

/** A video beside everything read from it. Choosing a line, a scene or a citation goes to that second. */
export default function ReadingVideo({ evidenceId, caseId, url, name, initialTime }: Props) {
  const query = useReading(evidenceId)
  const reading = query.data
  const { canEdit, rows, chosen, choose, found, boxesOn, boxCounts, toggleBoxes } = useChosen(reading, caseId)
  const video = useRef<HTMLVideoElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const wanted = useRef<number | null>(null)
  const [now, setNow] = useState(0)
  const [length, setLength] = useState(0)
  const [size, setSize] = useState<[number, number] | null>(null)
  const [playing, setPlaying] = useState(false)
  const [muted, setMuted] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [cannotPlay, setCannotPlay] = useState(false)
  // the browser plays the sound and has no reader for the picture (phone clips in HEVC): it says so only by a width of 0
  const [soundOnly, setSoundOnly] = useState(false)

  const go = useCallback((ms: number, play: boolean) => {
    const at = Math.max(0, ms)
    setNow(at)
    const player = video.current
    if (!player || player.readyState < 1) {
      wanted.current = at
      return
    }
    player.currentTime = at / 1000
    // a browser may refuse to start a video by itself; the moment is shown all the same
    if (play) void player.play()?.catch(() => {})
  }, [])

  useEffect(() => {
    if (initialTime !== undefined && Number.isFinite(initialTime)) go(initialTime * 1000, false)
  }, [initialTime, go])

  const chooseItem = (id: string) => {
    choose(id)
    const item = reading?.layers.flatMap((layer) => layer.items).find((one) => one.id === id)
    const start = item?.anchor.start_ms ?? (item ? momentOf(item) : null)
    if (start !== null && start !== undefined) go(start, true)
  }
  /** A box on the frame: what it says, with the frame held still. */
  const chooseBox = (id: string) => {
    video.current?.pause()
    choose(id)
  }

  const total = length || reading?.file.duration_ms || 0
  const scenes = useMemo(() => rows.filter((row) => row.group === "scenes" && row.start), [rows])
  const boxes = reading ? boxesAt(reading, boxesOn, now) : []
  const [width, height] = size ?? [reading?.file.width || 16, reading?.file.height || 9]
  const still = found ? momentOf(found.item) : null
  const toggle = () => {
    const player = video.current
    if (!player) return
    if (player.paused) void player.play()?.catch(() => setCannotPlay(true))
    else player.pause()
  }

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto lg:grid lg:grid-cols-[minmax(0,1fr)_380px] lg:overflow-hidden" data-tour="reading-video">
      <div className="flex min-h-0 shrink-0 flex-col gap-2 p-3 lg:shrink">
        <div ref={stage} className="grid h-[38vh] min-h-0 place-items-center rounded-md bg-black [container-type:size] lg:h-auto lg:flex-1">
          <div className="relative" style={{ width: `min(100cqw, calc(100cqh * ${width / height}))`, aspectRatio: `${width} / ${height}` }}>
            {(cannotPlay || soundOnly) && (
              <img src={momentUrl(evidenceId, playing ? Math.floor(now / 2000) * 2000 : now, 960)} alt={`The picture at ${clock(now)}`} className="size-full" />
            )}
            {!cannotPlay && (
              <video
                ref={video}
                src={url}
                aria-label={name ?? "Video"}
                className={soundOnly ? "hidden" : "size-full"}
                preload="metadata"
                playsInline
                onClick={toggle}
                onLoadedMetadata={(event) => {
                  const player = event.currentTarget
                  if (Number.isFinite(player.duration)) setLength(player.duration * 1000)
                  if (player.videoWidth) setSize([player.videoWidth, player.videoHeight])
                  setSoundOnly(player.videoWidth === 0)
                  if (wanted.current !== null) player.currentTime = wanted.current / 1000
                  wanted.current = null
                }}
                onTimeUpdate={(event) => setNow(event.currentTarget.currentTime * 1000)}
                onSeeked={(event) => setNow(event.currentTarget.currentTime * 1000)}
                onPlay={() => setPlaying(true)}
                onPause={() => setPlaying(false)}
                onError={() => setCannotPlay(true)}
              />
            )}
            <ReadingBoxes boxes={boxes} chosen={chosen} onChoose={chooseBox} />
          </div>
        </div>
        {cannotPlay && (
          <p role="status" className="text-xs text-muted-foreground">
            This browser cannot play this kind of video. The picture at each moment is shown instead; open the original in a video player to watch it.
          </p>
        )}
        {soundOnly && !cannotPlay && (
          <p role="status" className="text-xs text-muted-foreground">
            This browser plays the sound of this video and cannot show its moving picture. A still is shown for every other second; open the original in a video player to watch it.
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2" data-tour="reading-player">
          <Button size="icon-sm" variant="outline" aria-label={playing ? "Pause" : "Play"} onClick={toggle} disabled={cannotPlay}>
            {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
          </Button>
          <span className="font-mono text-xs tabular-nums" data-testid="video-clock">{clock(now)}{total ? ` / ${clock(total)}` : ""}</span>
          <div className="relative min-w-32 flex-1">
            <input
              type="range" min={0} max={Math.max(total, 1)} step={100} value={Math.min(now, total || now)}
              aria-label="Place in the video" aria-valuetext={clock(now)} className="block w-full accent-primary"
              onChange={(event) => go(Number(event.target.value), false)}
            />
            {total > 0 && scenes.length <= 100 && scenes.map((scene) => (
              <span key={scene.key} aria-hidden="true" className="pointer-events-none absolute -bottom-1 h-1.5 w-px bg-muted-foreground" style={{ left: `${(scene.start! / total) * 100}%` }} />
            ))}
          </div>
          <Button size="icon-sm" variant="ghost" aria-label={muted ? "Turn the sound on" : "Turn the sound off"} disabled={cannotPlay}
            onClick={() => { if (video.current) video.current.muted = !muted; setMuted(!muted) }}>
            {muted ? <VolumeX className="size-4" /> : <Volume2 className="size-4" />}
          </Button>
          <select aria-label="Playing speed" value={speed} disabled={cannotPlay} className="h-7 rounded border bg-background px-1 text-xs"
            onChange={(event) => { const next = Number(event.target.value); setSpeed(next); if (video.current) video.current.playbackRate = next }}>
            {[0.25, 0.5, 1, 1.5, 2].map((one) => <option key={one} value={one}>{one}×</option>)}
          </select>
          <Button size="icon-sm" variant="ghost" aria-label="Fill the screen" onClick={() => void stage.current?.requestFullscreen?.().catch(() => {})}>
            <Maximize className="size-4" />
          </Button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <BoxSwitches counts={boxCounts} on={boxesOn} onToggle={toggleBoxes} />
          {reading && <MoreLikeThis reading={reading} caseId={caseId} evidenceId={evidenceId} ms={now} name="Find pictures like this moment" />}
        </div>
        {boxCounts.size > 0 && <p className="text-xs text-muted-foreground">Boxes belong to the frames the readers looked at, and show while the video is on one of them.</p>}
      </div>
      {query.isLoading && <LoadingWords className="p-4">Opening what was read from this video…</LoadingWords>}
      {query.isError && <p role="alert" className="p-4 text-sm">What was read from this video could not be loaded. <button type="button" className="underline" onClick={() => void query.refetch()}>Try again</button></p>}
      {query.isSuccess && !reading && <p className="p-4 text-sm text-muted-foreground">This video has no list of moments yet. Process the file to make one.</p>}
      {reading && (
        <ReadingRail evidenceId={evidenceId} reading={reading} rows={rows} chosen={chosen} now={now} onChoose={chooseItem}>
          {found && (
            <ItemCard key={found.item.id} evidenceId={evidenceId} reading={reading} layer={found.layer} item={found.item} canEdit={canEdit}
              onChoose={chooseItem} onClose={() => choose(null)} onPlay={cannotPlay ? undefined : (ms) => go(ms, true)}
              onShowFrame={still !== null && boxOf(found.item) ? () => { video.current?.pause(); go(still, false) } : undefined} />
          )}
        </ReadingRail>
      )}
    </div>
  )
}
