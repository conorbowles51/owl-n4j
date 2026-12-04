import { useSyncExternalStore } from "react"
import { useLocation } from "react-router-dom"
import { useMediaQuery } from "@/hooks/use-media-query"

/** The conversation screens (pd-chat D): a case's Conversations and one phone's conversations. */
export function isConversationPath(pathname: string): boolean {
  return /^\/cases\/[^/]+\/(conversations|phones\/[^/]+\/records\/conversations)\/?$/.test(pathname)
}

/** Window event that opens the side menu as a drawer while the phone-width shell hides it. */
export const OPEN_SIDE_MENU = "loupe:open-side-menu"

/**
 * At phone width (under 768 px) on a conversation, the side menu's icon column and the case panel's rail fold away,
 * so the messages take the whole width, and a labelled bar at the bottom reaches the same places (the Narrow design
 * of 3 Dec 2026). Other screens keep the shell as it is.
 */
export function useNarrowPhoneShell(): boolean {
  const narrow = useMediaQuery("(max-width: 767px)")
  const { pathname } = useLocation()
  return narrow && isConversationPath(pathname)
}

// The Menu drawer's place for the case's tool bars (Report a problem, Guide, jobs, the Corroborate tray and the step
// history) while the phone-width shell keeps them off the conversation. The drawer sets it; the case layout reads it.
let toolsSlot: HTMLElement | null = null
const toolsSubs = new Set<() => void>()

export function setMenuToolsSlot(el: HTMLElement | null): void {
  if (toolsSlot === el) return
  toolsSlot = el
  toolsSubs.forEach((f) => f())
}

export function useMenuToolsSlot(): HTMLElement | null {
  return useSyncExternalStore(
    (cb) => {
      toolsSubs.add(cb)
      return () => {
        toolsSubs.delete(cb)
      }
    },
    () => toolsSlot,
    () => null,
  )
}
