import { useCallback, useEffect, useRef, useState } from "react"
import { useLocation } from "react-router-dom"

/** How long a returning page may take to grow tall enough for its old place, before the place is given up. */
export const KEPT_SCROLL_WAIT_MS = 10_000
const PREFIX = "loupeKeptScroll:"

/**
 * Stay in place (COMMON rule 5): a phone screen's scrolling pane keeps its place when a person opens a record and
 * comes Back. The browser restores the window's scroll only, and these screens scroll a pane of their own, so the
 * pane's position is saved per history entry (the location's key) and put back when that entry is shown again, as
 * soon as the pane's content is tall enough to hold it. A new visit to the same address starts at the top. The place
 * is given up after KEPT_SCROLL_WAIT_MS, or at once when the person scrolls, clicks or types first.
 *
 * Returns a callback ref for the scrolling element.
 */
export function useKeptScroll(name: string): (el: HTMLElement | null) => void {
  const { key } = useLocation()
  const storeKey = `${PREFIX}${name}:${key}`
  // the element lives in a ref (it is written to); the state only says it changed, so the effect runs again
  // React detaches and re-attaches an inline ref on every render: only a different element runs the effect again
  const pane = useRef<HTMLElement | null>(null)
  const last = useRef<HTMLElement | null>(null)
  const [attached, setAttached] = useState(0)
  const ref = useCallback((node: HTMLElement | null) => {
    pane.current = node
    if (!node || node === last.current) return
    last.current = node
    setAttached((n) => n + 1)
  }, [])

  useEffect(() => {
    const el = pane.current
    if (!el) return
    const saved = Number(read(storeKey) ?? 0)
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
      if (settled) write(storeKey, String(Math.round(el.scrollTop)))
    }
    el.addEventListener("scroll", onScroll, { passive: true })
    for (const t of ["wheel", "touchstart", "keydown", "mousedown"]) el.addEventListener(t, give, { passive: true })
    return () => {
      window.clearInterval(timer)
      el.removeEventListener("scroll", onScroll)
      for (const t of ["wheel", "touchstart", "keydown", "mousedown"]) el.removeEventListener(t, give)
    }
  }, [attached, storeKey])

  return ref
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
