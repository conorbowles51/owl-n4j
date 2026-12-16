import { lazy, useEffect, useState } from "react"
import { Outlet, useLocation, useMatch } from "react-router-dom"
import { AppSidebar } from "@/components/ui/sidebar"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { ErrorBoundary } from "@/components/ui/error-boundary"
import {
  ResizablePanelGroup,
  ResizablePanel,
  ResizableHandle,
} from "@/components/ui/resizable"
import { useUIStore } from "@/stores/ui.store"
import { LazyPanel } from "@/components/ui/lazy-panel"
import { useGlobalShortcuts } from "@/hooks/use-global-shortcuts"
import { useRouteSpeed } from "@/lib/route-speed"
import { FinancialViewUpdatingNotice } from "@/components/FinancialViewUpdatingNotice"
import { AppStartWaiting } from "@/app/app-start-waiting"
import { OPEN_SIDE_MENU, setMenuToolsSlot, useNarrowPhoneShell } from "@/features/phones/common/narrow-shell"

// The app-level chat panel opens only on request; its code (chat, document viewer, markdown) loads then, not with
// the shell.
const ChatSidePanel = lazy(() =>
  import("@/features/chat/components/ChatSidePanel").then((m) => ({ default: m.ChatSidePanel }))
)

export function AppLayout() {
  const chatPanelOpen = useUIStore((s) => s.chatPanelOpen)
  const setChatPanelOpen = useUIStore((s) => s.setChatPanelOpen)
  const caseMatch = useMatch("/cases/:id/*")
  const currentCaseId = caseMatch?.params.id ?? null
  const isGraphRoute = !!useMatch("/cases/:id/graph")
  const isChatRoute = !!useMatch("/cases/:id/chat")
  const isAgentRoute = !!useMatch("/cases/:id/agent")
  const isCaseRoute = !!caseMatch

  const graphPanelCollapsed = useUIStore((s) => s.graphPanelCollapsed)
  const graphPanelTab = useUIStore((s) => s.graphPanelTab)
  const setGraphPanelCollapsed = useUIStore((s) => s.setGraphPanelCollapsed)
  const expandGraphPanelTo = useUIStore((s) => s.expandGraphPanelTo)

  // Routes that manage their own side panel
  const hasSelfManagedPanel = isGraphRoute || isChatRoute || isAgentRoute

  useGlobalShortcuts(currentCaseId)
  // How long each page takes to show its data, from every route (lib/route-speed.ts).
  useRouteSpeed()

  // Keyboard shortcut: Ctrl+Shift+L — works globally
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && e.key === "L") {
        e.preventDefault()
        if (hasSelfManagedPanel) {
          // Graph/chat routes manage their own chat panel
          if (!graphPanelCollapsed && graphPanelTab === "chat") {
            setGraphPanelCollapsed(true)
          } else {
            expandGraphPanelTo("chat")
          }
        } else if (isCaseRoute) {
          // Other case routes: toggle the CaseLayout side panel to chat
          if (!graphPanelCollapsed && graphPanelTab === "chat") {
            setGraphPanelCollapsed(true)
          } else {
            expandGraphPanelTo("chat")
          }
        } else {
          setChatPanelOpen(!chatPanelOpen)
        }
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [chatPanelOpen, setChatPanelOpen, hasSelfManagedPanel, isCaseRoute, graphPanelCollapsed, graphPanelTab, setGraphPanelCollapsed, expandGraphPanelTo])

  // A conversation at phone width hides the side menu; its bottom bar's Menu opens it as a drawer (pd-chat D)
  const phoneShell = useNarrowPhoneShell()
  const [menuDrawer, setMenuDrawer] = useState(false)
  useEffect(() => {
    const open = () => setMenuDrawer(true)
    window.addEventListener(OPEN_SIDE_MENU, open)
    return () => window.removeEventListener(OPEN_SIDE_MENU, open)
  }, [])
  useEffect(() => {
    if (!phoneShell) setMenuDrawer(false)
  }, [phoneShell])
  // going anywhere from the drawer, by the menu or by a tool in it, closes it
  const { pathname, search } = useLocation()
  useEffect(() => {
    setMenuDrawer(false)
  }, [pathname, search])

  // Only show app-level chat for non-case routes
  const showAppChat = chatPanelOpen && !isCaseRoute && !!currentCaseId

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      {!phoneShell && <AppSidebar />}
      {phoneShell && menuDrawer && (
        <div className="fixed inset-0 z-50 flex flex-col" role="dialog" aria-modal="true" aria-label="Menu">
          {/* the case's tool bars, kept off the conversation at this width, sit across the top of the drawer */}
          <div ref={setMenuToolsSlot} className="flex shrink-0 flex-col bg-background empty:hidden" data-testid="menu-tools" />
          <div className="flex min-h-0 flex-1">
            <div className="h-full" onClick={(e) => (e.target as HTMLElement).closest("a") && setMenuDrawer(false)}>
              <AppSidebar drawer />
            </div>
            <Tooltip>
              <TooltipTrigger asChild>
                <button type="button" className="flex-1 bg-black/40" aria-label="Close the menu" onClick={() => setMenuDrawer(false)} />
              </TooltipTrigger>
              <TooltipContent>Close the menu</TooltipContent>
            </Tooltip>
          </div>
        </div>
      )}
      <ResizablePanelGroup orientation="horizontal" className="flex-1">
        <ResizablePanel id="main-content" order={1} defaultSize="100" minSize="40">
          <main className="relative h-full overflow-hidden">
            <ErrorBoundary level="page">
              <Outlet />
            </ErrorBoundary>
            {/* Figures answered from a previous copy while they are recomputed are never shown as current. */}
            <FinancialViewUpdatingNotice />
            {/* A painted document whose page has asked for nothing after 2 s says so (app start under load). */}
            <AppStartWaiting />
          </main>
        </ResizablePanel>
        {showAppChat && (
          <>
            <ResizableHandle withHandle />
            <ResizablePanel id="chat-panel" order={2} defaultSize="25" minSize="20" maxSize="45">
              <LazyPanel words="Opening the chat…">
                <ChatSidePanel caseId={currentCaseId} />
              </LazyPanel>
            </ResizablePanel>
          </>
        )}
      </ResizablePanelGroup>
    </div>
  )
}
