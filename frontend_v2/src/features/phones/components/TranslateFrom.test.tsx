import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

const api = vi.hoisted(() => ({ getTranslationLanguages: vi.fn() }))
vi.mock("../api", async (orig) => ({ ...(await orig<object>()), ...api }))
import { TranslateFrom } from "./TranslateFrom"

describe("TranslateFrom", () => {
  it("lets a person name a language the identifier does not know, from the models on this server", async () => {
    api.getTranslationLanguages.mockResolvedValue([{ language: "ht", name: "Haitian Creole" }, { language: "es", name: "Spanish" }])
    const ask = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TranslateFrom busy={false} onAsk={ask} />
      </QueryClientProvider>,
    )
    fireEvent.click(screen.getByRole("button", { name: "Translate from a language you choose" }))
    await waitFor(() => expect(screen.getByRole("option", { name: "Haitian Creole" })).toBeInTheDocument())
    expect(screen.getByRole("button", { name: "Translate" })).toBeDisabled()
    fireEvent.change(screen.getByLabelText("Translate from"), { target: { value: "ht" } })
    fireEvent.click(screen.getByRole("button", { name: "Translate" }))
    expect(ask).toHaveBeenCalledWith("ht")
  })
})
