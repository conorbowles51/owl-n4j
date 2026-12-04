import { useCallback, useContext, useEffect, useRef } from "react"
import { UNSAFE_LocationContext } from "react-router-dom"

/** How long a returning page may take to grow tall enough for its old place, before the place is given up. */
export const KEPT_SCROLL_WAIT_MS = 10_000
const PREFIX = "loupeKeptScroll:"
const GIVE_UP_ON = ["wheel", "touchstart", "keydown", "mousedown"] as const

/**
 * Stay in place (COMMON rule 5): a phone screen's scrolling pane keeps its place when a person opens a record and
 * comes Back. The browser restores the window's scroll only, and these screens scroll a pane of their own, so the
 * pane's position is saved per history entry (the location's key) and put back when that entry is shown again, as
 * soon as the pane's content is tall enough to hold it. A new visit to the same address starts at the top. The place
 * is given up after KEPT_SCROLL_WAIT_MS, or at once when the person scrolls, clicks or types first.
 *
 * Returns a callback ref for the scrolling element. It sets nothing in React state, so it adds no render.
 */
export function useKeptScroll(name: string): (el: HTMLElement | null) => void {
  // read without useLocation, which throws outside a router: a list drawn outside one keeps nothing
  const key = (useContext(UNSAFE_LocationContext) as { location?: { key?: string } } | null)?.location?.key ?? null
  const routed = key !== null
  const storeKey = useRef(`${PREFIX}${name}:${key}`)
  useEffect(() => {
    storeKey.current = `${PREFIX}${name}:${key}`
  }, [name, key])
  const node = useRef<HTMLElement | null>(null)
  const detach = useRef<(() => void) | null>(null)

  return useCallback((el: HTMLElement | null) => {
    if (el === node.current) return
    detach.current?.()
    detach.current = null
    node.current = el
    if (el && routed) detach.current = keep(el, () => storeKey.current)
  }, [routed])
}

/** Restores ``el`` to its saved place for the current entry and saves its place as it scrolls; returns the undo. */
function keep(el: HTMLElement, storeKey: () => string): () => void {
  const saved = Number(read(storeKey()) ?? 0)
  let settled = !(saved > 0)
  const started = Date.now()
  const give = () => { settled = true }
  const tryRestore = () => {
    if (settled) return
    if (el.scrollHeight - el.clientHeight >= saved) {
      el.scrollTop = saved
      settled = true
    } else if (Date.now() - started > KEPT_SCROLL_WAIT_MS) settled = true
  }
  const timer = window.setInterval(() => {
    tryRestore()
    if (settled) window.clearInterval(timer)
  }, 100)
  tryRestore()
  const onScroll = () => {
    if (settled) write(storeKey(), String(Math.round(el.scrollTop)))
  }
  el.addEventListener("scroll", onScroll, { passive: true })
  for (const t of GIVE_UP_ON) el.addEventListener(t, give, { passive: true })
  return () => {
    window.clearInterval(timer)
    el.removeEventListener("scroll", onScroll)
    for (const t of GIVE_UP_ON) el.removeEventListener(t, give)
  }
}

function read(k: string): string | null {
  try {
    return sessionStorage.getItem(k)
  } catch {
    return null
  }
}

function write(k: string, v: string) {
  try {
    sessionStorage.setItem(k, v)
  } catch {
    // storage full or refused: the place is simply not kept
  }
}
