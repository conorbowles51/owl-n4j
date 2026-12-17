import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ThemeContext, type Theme } from "@/lib/theme-context"
import { SidebarQuickSwitches } from "./sidebar-quick-switches"

const server = vi.hoisted(() => ({ guidance: "on" as "on" | "off", puts: [] as unknown[] }))
vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string, opts?: { method?: string; body?: { guidance: "on" | "off" } }) => {
    if (opts?.method === "PUT" && url === "/api/guidance/me") {
      server.puts.push(opts.body)
      server.guidance = opts.body!.guidance
    }
    return { guidance: server.guidance, source: "user", case_default: null, tips_off: [], tours: {}, history_collapsed: false }
  },
}))

function mount(theme: Theme, expanded = true) {
  const setTheme = vi.fn()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <ThemeContext.Provider value={{ theme, setTheme }}>
        <MemoryRouter initialEntries={["/cases/case-1/workspace"]}>
          <TooltipProvider>
            <Routes>
              <Route path="/cases/:id/*" element={<SidebarQuickSwitches expanded={expanded} />} />
            </Routes>
          </TooltipProvider>
        </MemoryRouter>
      </ThemeContext.Provider>
    </QueryClientProvider>,
  )
  return setTheme
}

describe("SidebarQuickSwitches", () => {
  it("shows dark mode and tours-and-tips as labelled switches, and each one changes its saved choice", async () => {
    server.guidance = "on"
    server.puts = []
    const setTheme = mount("dark")
    const dark = screen.getByRole("switch", { name: "Dark mode" })
    expect(dark).toHaveAttribute("aria-checked", "true")
    fireEvent.click(dark)
    expect(setTheme).toHaveBeenCalledWith("light")

    const tips = screen.getByRole("switch", { name: "Tours and tips" })
    await waitFor(() => expect(tips).toHaveAttribute("aria-checked", "true"))
    fireEvent.click(tips)
    await waitFor(() => expect(server.puts).toEqual([{ guidance: "off", case_id: "case-1" }]))
    await waitFor(() => expect(tips).toHaveAttribute("aria-checked", "false"))
  })

  it("light mode turns on dark from the switch, and the collapsed menu keeps both as buttons", async () => {
    server.guidance = "off"
    const setTheme = mount("light", false)
    const dark = screen.getByRole("button", { name: "Dark mode" })
    expect(dark).toHaveAttribute("aria-pressed", "false")
    fireEvent.click(dark)
    expect(setTheme).toHaveBeenCalledWith("dark")
    await waitFor(() => expect(screen.getByRole("button", { name: "Tours and tips" })).toHaveAttribute("aria-pressed", "false"))
  })
})
