import { useMemo, useState } from "react"
import { ZoomIn, ZoomOut } from "lucide-react"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { momentUrl, useReading } from "./reading.api"
import { boxesAt } from "./reading"
import { BoxSwitches, ReadingBoxes } from "./ReadingBoxes"
import { MoreLikeThis } from "./MoreLikeThis"
import { ItemCard } from "./ItemCard"
import { ReadingRail } from "./ReadingRail"
import { useChosen } from "./use-chosen"

const ZOOMS = [1, 1.5, 2, 3, 4]

interface Props {
  evidenceId: string
  caseId?: string
  /** the picture as the browser holds it */
  src?: string
  name?: string
  /** the box of a search hit: its item is shown chosen */
  initialBox?: readonly number[]
  onLoad?: () => void
}

/** A picture with the boxes of what was read from it, and the list beside it. */
export default function ReadingImage({ evidenceId, caseId, src, name, initialBox, onLoad }: Props) {
  const query = useReading(evidenceId)
  const reading = query.data
  const { canEdit, rows, chosen, choose, found, boxesOn, boxCounts, toggleBoxes } = useChosen(reading, caseId, initialBox)
  const [size, setSize] = useState<[number, number] | null>(null)
  const [zoom, setZoom] = useState(0)
  const [copy, setCopy] = useState<"no" | "copy" | "none">("no")
  const boxes = useMemo(() => (reading ? boxesAt(reading, boxesOn, null) : []), [reading, boxesOn])
  const [width, height] = size ?? [reading?.file.width || 4, reading?.file.height || 3]
  const shown = copy === "copy" ? momentUrl(evidenceId, 0, 960) : src

  const picture = (
    <div className={reading ? "flex min-h-0 shrink-0 flex-col gap-2 p-3 lg:shrink" : "flex min-h-0 flex-1 flex-col gap-2 p-3"}>
      <div className={cn("min-h-0 overflow-auto rounded-md bg-muted/50 [container-type:size]", reading ? "h-[45vh] lg:h-auto lg:flex-1" : "flex-1")}>
        <div className="relative m-auto" style={{ width: `min(${ZOOMS[zoom] * 100}cqw, calc(${ZOOMS[zoom] * 100}cqh * ${width / height}))`, aspectRatio: `${width} / ${height}` }}>
          {copy !== "none" && shown && (
            <img
              src={shown}
              alt={name ?? "Evidence picture"}
              className="size-full"
              onLoad={(event) => {
                const { naturalWidth, naturalHeight } = event.currentTarget
                if (naturalWidth) setSize([naturalWidth, naturalHeight])
                onLoad?.()
              }}
              onError={() => { setCopy(copy === "no" ? "copy" : "none"); onLoad?.() }}
            />
          )}
          {size && <ReadingBoxes boxes={boxes} chosen={chosen} onChoose={choose} />}
        </div>
      </div>
      {copy === "copy" && <p role="status" className="text-xs text-muted-foreground">This browser cannot show the original kind of picture. This is a smaller copy made for looking at.</p>}
      {copy === "none" && <p role="alert" className="text-sm text-destructive">The picture could not be shown. Open the original in a new tab.</p>}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <BoxSwitches counts={boxCounts} on={boxesOn} onToggle={toggleBoxes} />
        <div className="flex items-center gap-1" data-tour="reading-zoom">
          {reading && <MoreLikeThis reading={reading} caseId={caseId} evidenceId={evidenceId} name="Find pictures like this" />}
          <Button size="icon-sm" variant="ghost" aria-label="Smaller" disabled={zoom === 0} onClick={() => setZoom(zoom - 1)}><ZoomOut className="size-4" /></Button>
          <span className="w-10 text-center text-xs tabular-nums">{ZOOMS[zoom] * 100}%</span>
          <Button size="icon-sm" variant="ghost" aria-label="Larger" disabled={zoom === ZOOMS.length - 1} onClick={() => setZoom(zoom + 1)}><ZoomIn className="size-4" /></Button>
        </div>
      </div>
      {query.isError && <p role="alert" className="text-sm">What was read from this picture could not be loaded. <button type="button" className="underline" onClick={() => void query.refetch()}>Try again</button></p>}
    </div>
  )

  if (!reading) return <div className="flex h-full min-h-0 flex-col" data-tour="reading-image">{picture}</div>
  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto lg:grid lg:grid-cols-[minmax(0,1fr)_380px] lg:overflow-hidden" data-tour="reading-image">
      {picture}
      <ReadingRail evidenceId={evidenceId} reading={reading} rows={rows} chosen={chosen} now={null} onChoose={choose}>
        {found && <ItemCard key={found.item.id} evidenceId={evidenceId} reading={reading} layer={found.layer} item={found.item} canEdit={canEdit} onChoose={choose} onClose={() => choose(null)} />}
      </ReadingRail>
    </div>
  )
}
