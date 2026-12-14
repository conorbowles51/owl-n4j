import { useEffect, useRef } from "react"

import { useUIStore } from "@/stores/ui.store"

/**
 * Below md the case side panel (Details / AI Chat / Notebook) covers the whole page, and its open state is remembered
 * across pages and visits. So at that width each page starts with the panel collapsed: the page shows, with the rail
 * to open the panel. A panel opened on the page itself (a file selected, a deep link, the rail) stays open. Wider
 * screens are unchanged: there the panel sits beside the page.
 */
export function useNarrowPanelStartsCollapsed(pathname: string, narrow: boolean): void {
  const openedOn = useRef<string | null>(null)

  // The browser's address, not a prop: a new page's own mount effects (a deep link opening a file) run before this
  // layout's effects, and the address has already changed by then.
  useEffect(
    () =>
      useUIStore.subscribe((state, previous) => {
        if (previous.graphPanelCollapsed && !state.graphPanelCollapsed) openedOn.current = window.location.pathname
      }),
    [],
  )

  useEffect(() => {
    if (!narrow) return
    const { graphPanelCollapsed, setGraphPanelCollapsed } = useUIStore.getState()
    if (!graphPanelCollapsed && openedOn.current !== window.location.pathname) setGraphPanelCollapsed(true)
  }, [pathname, narrow])
}
