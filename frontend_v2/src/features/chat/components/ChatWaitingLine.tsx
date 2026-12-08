import { useState } from "react"
import { Loader2 } from "lucide-react"

import { formatElapsed, useElapsedSeconds } from "@/features/agent/agent-run-progress"

/** After this long the line says the answer is saved even if the page is closed. */
const LEAVE_AFTER_S = 30

/** What a person reads while a chat answer is on its way: what is happening and for how long, never a bare spinner. */
export function ChatWaitingLine({ className = "" }: { className?: string }) {
  const [startedAtMs] = useState(() => Date.now())
  const elapsed = useElapsedSeconds(startedAtMs)
  return (
    <div className={`flex items-center gap-2 text-sm text-muted-foreground ${className}`} role="status" aria-live="polite">
      <Loader2 className="size-3.5 shrink-0 animate-spin text-amber-500" />
      <span>
        Searching the case and writing an answer · {formatElapsed(elapsed)} so far
        {/* a closed page does not stop the answer: it is saved to the conversation list when ready (task walk 8 Dec:
            a question left at 91 s was saved at 4 min 9 s and asked again in the meantime) */}
        {elapsed >= LEAVE_AFTER_S && ". You can leave this page: the answer is saved to your conversations when it is ready."}
      </span>
    </div>
  )
}
