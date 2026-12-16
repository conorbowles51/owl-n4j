import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/lib/cn"
import { GROUPS, type Group, type ShownBox } from "./reading"
import { GROUP_BORDER } from "./group-style"

/** The boxes over a picture or a frame. Each one is a button that shows what was read there. */
export function ReadingBoxes({ boxes, chosen, onChoose }: { boxes: ShownBox[]; chosen: string | null; onChoose: (id: string) => void }) {
  return (
    <div className="pointer-events-none absolute inset-0" data-testid="reading-boxes">
      {boxes.map(({ key, group, words, box: [left, top, right, bottom] }) => (
        <Tooltip key={key}>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`${GROUPS[group].one}: ${words}`}
              aria-pressed={chosen === key}
              onClick={() => onChoose(key)}
              data-box-group={group}
              className={cn(
                "pointer-events-auto absolute rounded-[2px] border-2 ring-1 ring-white/80 hover:bg-white/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
                GROUP_BORDER[group],
                chosen === key && "border-4 bg-white/15"
              )}
              style={{ left: `${left * 100}%`, top: `${top * 100}%`, width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%` }}
            />
          </TooltipTrigger>
          <TooltipContent className="max-w-xs break-words">{words}</TooltipContent>
        </Tooltip>
      ))}
    </div>
  )
}

/** The switches for the boxes, each with how many items it draws. */
export function BoxSwitches({ counts, on, onToggle }: { counts: Map<Group, number>; on: ReadonlySet<Group>; onToggle: (group: Group) => void }) {
  if (!counts.size) return null
  return (
    <fieldset className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs" data-tour="reading-boxes">
      <legend className="sr-only">Boxes drawn on the picture</legend>
      <span className="text-muted-foreground" aria-hidden="true">Boxes</span>
      {[...counts].map(([group, count]) => (
        <label key={group} className="flex cursor-pointer items-center gap-1.5">
          <input type="checkbox" className="accent-primary" checked={on.has(group)} onChange={() => onToggle(group)} data-tour={`reading-boxes-${group}`} />
          <span aria-hidden="true" className={cn("size-3 rounded-[2px] border-2", GROUP_BORDER[group])} />
          {GROUPS[group].name} <span className="tabular-nums text-muted-foreground">{count}</span>
        </label>
      ))}
    </fieldset>
  )
}
