import { useId, type ReactNode } from "react"
import { useParams } from "react-router-dom"
import { CircleHelp, Moon, Sun } from "lucide-react"
import { cn } from "@/lib/cn"
import { useTheme } from "@/lib/theme-context"
import { useGuidance } from "@/features/guidance/settings"
import { Switch } from "@/components/ui/switch"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"

/** The theme actually showing: "system" follows the computer's own setting. */
function showingDark(theme: string) {
  if (theme === "dark") return true
  if (theme === "light") return false
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-color-scheme: dark)").matches
}

/**
 * Dark mode and tours-and-tips, one click from every screen at the foot of the side menu. Both were only in
 * Settings. They change the same saved choices Settings does: the theme in this browser, guidance on the server.
 */
export function SidebarQuickSwitches({ expanded }: { expanded: boolean }) {
  const { id: caseId } = useParams()
  const { theme, setTheme } = useTheme()
  const g = useGuidance(caseId ?? null)
  const dark = showingDark(theme)
  const darkId = useId()
  const tipsId = useId()
  const toggleTheme = () => setTheme(dark ? "light" : "dark")
  const toggleTips = () => void g.turn(g.on ? "off" : "on").catch(() => undefined)
  const tipsDisabled = !g.loaded || g.saving

  if (!expanded) {
    const iconButton = (label: string, onClick: () => void, icon: ReactNode, pressed: boolean, disabled = false) => (
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={label}
            aria-pressed={pressed}
            disabled={disabled}
            onClick={onClick}
            className={cn(
              "mx-auto flex h-10 w-10 items-center justify-center rounded-md text-sidebar-muted hover:bg-slate-50 hover:text-sidebar-foreground disabled:opacity-50 dark:hover:bg-white/[0.055]",
              pressed && "text-primary",
            )}
          >
            {icon}
          </button>
        </TooltipTrigger>
        <TooltipContent side="right" sideOffset={10}>{label}: {pressed ? "on" : "off"}</TooltipContent>
      </Tooltip>
    )
    return (
      <div className="flex flex-col gap-1 pb-1" data-guide="quick-switches">
        {iconButton("Dark mode", toggleTheme, dark ? <Moon className="size-4" /> : <Sun className="size-4" />, dark)}
        {iconButton("Tours and tips", toggleTips, <CircleHelp className="size-4" />, g.on, tipsDisabled)}
      </div>
    )
  }

  const row = "flex items-center gap-2.5 rounded-md px-3 py-1.5 text-xs text-sidebar-muted"
  return (
    <div className="flex flex-col gap-0.5 pb-1" data-guide="quick-switches">
      <div className={row}>
        {dark ? <Moon className="size-4 shrink-0" aria-hidden="true" /> : <Sun className="size-4 shrink-0" aria-hidden="true" />}
        <label htmlFor={darkId} className="flex-1 cursor-pointer select-none text-sidebar-foreground">Dark mode</label>
        <Switch id={darkId} size="sm" checked={dark} onCheckedChange={toggleTheme} />
      </div>
      <div className={row}>
        <CircleHelp className="size-4 shrink-0" aria-hidden="true" />
        <label htmlFor={tipsId} className="flex-1 cursor-pointer select-none text-sidebar-foreground">Tours and tips</label>
        <Switch id={tipsId} size="sm" checked={g.on} disabled={tipsDisabled} onCheckedChange={toggleTips} />
      </div>
    </div>
  )
}
