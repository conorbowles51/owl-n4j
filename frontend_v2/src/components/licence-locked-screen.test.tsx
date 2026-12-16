import { act, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { LicenceLockedScreen } from "./licence-locked-screen"

const locked = { locked: true, message: "The licence has expired. Your case data is untouched.", expires: 1_800_000_000 }

afterEach(() => vi.unstubAllGlobals())

it("says why Loupe is locked and opens once it is valid", async () => {
  const read = vi.fn().mockResolvedValueOnce(locked).mockResolvedValue({ locked: false })
  const onOpen = vi.fn()
  render(<LicenceLockedScreen first={locked} read={read} onOpen={onOpen} />)
  expect(screen.getByText(/Your case data is untouched/)).toBeTruthy()
  expect(screen.queryByText("Export your cases")).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "Check again" }))
  await screen.findByText("Loupe is still locked.")
  expect(onOpen).not.toHaveBeenCalled()
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Check again" })) })
  expect(onOpen).toHaveBeenCalled()
})

it("offers a case's export only when the licence leaves it open", async () => {
  const fetch = vi.fn(async (url: string, init?: RequestInit) => init?.method === "POST"
    ? new Response("{}", { status: 202 })
    : new Response(JSON.stringify(url.endsWith("/exports") ? { exports: [{ id: "e1", status: "complete" }] }
      : [{ id: "c1", title: "Synthetic case" }])))
  vi.stubGlobal("fetch", fetch)
  render(<LicenceLockedScreen first={{ ...locked, export_open: true }} read={vi.fn()} onOpen={vi.fn()} />)
  fireEvent.click(await screen.findByRole("button", { name: "Export" }))
  expect((await screen.findByRole("link", { name: "Download" })).getAttribute("href")).toBe("/api/cases/c1/exports/e1/download")
})
