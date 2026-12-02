import { useState } from "react"

/** One quiet ring for how Loupe read a message (READING_FLAGS), its words on hover and, for a touch screen with no
 * hover, on a tap. The screen explains the ring once (READING_NOTE). */
export function ReadingMark({ words }: { words: string }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className="inline-flex h-4 w-4 items-center justify-center" title={words} aria-label={words} aria-expanded={open}
        data-testid="reading-mark" onClick={(e) => (e.stopPropagation(), setOpen((o) => !o))}>
        <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full border border-current" />
      </button>
      {open && <span className="basis-full max-w-prose text-xs text-muted-foreground" role="note">{words}</span>}
    </>
  )
}
