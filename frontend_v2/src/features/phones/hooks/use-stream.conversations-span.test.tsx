import { renderHook, waitFor } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

// followups 4 Dec: Conversations' own list (no source passed) loaded a 647-message chat over 173 days with one
// window request a day, about 45 s of requests and a page render per reply. It now asks for runs of whole days.
const api = vi.hoisted(() => ({ streamIndex: vi.fn(), streamWindow: vi.fn(), streamLocate: vi.fn() }))
vi.mock("../api", async (orig) => ({ ...(await orig<typeof import("../api")>()), ...api }))

import { useStream } from "./use-stream"

const DAYS = Array.from({ length: 30 }, (_, k) => `2026-01-${String(k + 1).padStart(2, "0")}`)

describe("Conversations' list loads a short result in runs of days", () => {
  it("asks once for 30 days of 2 messages, with the first and last day, and lists every row in order", async () => {
    api.streamIndex.mockResolvedValue({
      snapshot: "s1", counts: { events: 60 }, full_load_rows: 5000, no_time_count: 0, no_time_position: "last",
      items: DAYS.map((day) => ({ day, header: day, zone_label: "UTC", count: 2 })),
    })
    api.streamWindow.mockImplementation(async (_f, _s, day: string, _o, _l, _sig, until?: string) => ({
      items: DAYS.filter((d) => d >= day && d <= (until ?? day)).flatMap((d) => [{ event_uid: `${d}:0` }, { event_uid: `${d}:1` }]),
    }))
    const { result } = renderHook(() => useStream({ case_id: "c" } as never))
    await waitFor(() => expect(result.current.item(result.current.count - 1).type === "row" && (result.current.item(result.current.count - 1) as { row: unknown }).row).toBeTruthy())
    expect(api.streamWindow).toHaveBeenCalledTimes(1)
    expect(api.streamWindow.mock.calls[0].slice(2)).toEqual(["2026-01-01", 0, 60, undefined, "2026-01-30"])
    const uids: string[] = []
    for (let i = 0; i < result.current.count; i++) {
      const it = result.current.item(i)
      if (it.type === "row") uids.push((it.row as unknown as { event_uid: string }).event_uid)
    }
    expect(uids).toEqual(DAYS.flatMap((d) => [`${d}:0`, `${d}:1`]))
  })
})
