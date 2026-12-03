import { useId, useState } from "react"
import { Bot } from "lucide-react"
import { cn } from "@/lib/cn"
import { readByLoupeExplanation, readByLoupeWords, type LoupeReading } from "./read-by-loupe"

/**
 * The "Read by Loupe" marker (pd-found B), on every reading a model made until a person confirms it: a small mark in
 * the model's own colour, never a verdict colour (no green for true, no red for false), with its explanation on hover
 * and, on a touch screen, on a tap. Exports print the same words (``readByLoupeWords``).
 */
export function ReadByLoupe({ reading, className }: { reading: LoupeReading; className?: string }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const words = readByLoupeWords(reading)
  const explanation = readByLoupeExplanation(reading)
  const confirmed = reading.state === "confirmed"
  return (
    <span className={cn("relative inline-flex", className)}>
      <button
        type="button"
        data-read-by-loupe={reading.state}
        title={explanation}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        onClick={(e) => (e.stopPropagation(), setOpen((o) => !o))}
        className={cn(
          "inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-px text-xs font-medium",
          confirmed ? "border-border text-muted-foreground" : "border-status-model/50 bg-status-model-soft text-status-model",
        )}
      >
        <Bot className="size-3 shrink-0" aria-hidden />
        {words}
      </button>
      {open && (
        <span id={id} role="note" className="absolute left-0 top-full z-20 mt-1 w-72 rounded-md border bg-popover p-2 text-xs text-popover-foreground shadow-md">
          {explanation}
        </span>
      )}
    </span>
  )
}
