import { FolderOpen, Menu, MessageSquare, FileText, Smartphone } from "lucide-react"
import { NavLink } from "react-router-dom"
import { useUIStore } from "@/stores/ui.store"
import { OPEN_SIDE_MENU } from "./narrow-shell"

const item = "flex min-h-11 flex-1 flex-col items-center justify-center gap-0.5 text-[11px] font-medium text-muted-foreground aria-[current=page]:text-foreground"

/**
 * The labelled bottom bar a conversation shows at phone width (pd-chat D), in place of the side menu's 17 unlabelled
 * icons and the case panel's rail: Cases, Phones, Evidence, Ask, and Menu for everything else. Every target is at
 * least 44 px tall.
 */
export function NarrowCaseBar({ caseId }: { caseId: string }) {
  const c = encodeURIComponent(caseId)
  return (
    <nav aria-label="Case" className="flex shrink-0 border-t bg-card" data-testid="narrow-case-bar">
      <NavLink to="/cases" end className={item}><FolderOpen className="size-4" aria-hidden />Cases</NavLink>
      <NavLink to={`/cases/${c}/phones`} className={item}><Smartphone className="size-4" aria-hidden />Phones</NavLink>
      <NavLink to={`/cases/${c}/evidence`} className={item}><FileText className="size-4" aria-hidden />Evidence</NavLink>
      <button type="button" className={item} onClick={() => useUIStore.getState().expandGraphPanelTo("chat")}><MessageSquare className="size-4" aria-hidden />Ask</button>
      <button type="button" className={item} onClick={() => window.dispatchEvent(new Event(OPEN_SIDE_MENU))}><Menu className="size-4" aria-hidden />Menu</button>
    </nav>
  )
}
