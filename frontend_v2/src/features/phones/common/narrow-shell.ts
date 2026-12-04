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
