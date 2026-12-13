import { describe, expect, it } from "vitest"
import { blurPicture, resetShownPictures, showPicture } from "./shown-pictures"
import { renderHook, act } from "@testing-library/react"
import { useShownPictures } from "./shown-pictures"

describe("shown pictures (blur again, the call notes of 13 Dec)", () => {
  it("a picture blurred again stays blurred when opened, until the person presses Show", () => {
    resetShownPictures()
    const { result } = renderHook(() => useShownPictures("c"))
    expect(result.current.isShown("f1")).toBe(false)
    act(() => showPicture("c", "f1", true))
    expect(result.current.isShown("f1")).toBe(true)
    act(() => blurPicture("c", "f1"))
    expect(result.current.isShown("f1")).toBe(false)
    act(() => showPicture("c", "f1", true))
    expect(result.current.isShown("f1")).toBe(false)
    act(() => showPicture("c", "f1"))
    expect(result.current.isShown("f1")).toBe(true)
  })
  it("keeps each case's choices apart and ignores a missing file", () => {
    resetShownPictures()
    const { result } = renderHook(() => useShownPictures("c"))
    act(() => showPicture("other", "f1"))
    expect(result.current.isShown("f1")).toBe(false)
    act(() => result.current.show(null))
    expect(result.current.isShown(null)).toBe(false)
  })
})
