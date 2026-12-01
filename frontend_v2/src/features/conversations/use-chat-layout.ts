import { useCallback, useState } from "react"

const KEY = "loupe.conversations.layout"

/** How a conversation is shown, kept on this browser: "chat" (the default, lx-chatreader A) or "rows". */
export function useChatLayout(): ["chat" | "rows", (v: "chat" | "rows") => void] {
  const [layout, set] = useState<"chat" | "rows">(() => {
    try {
      return localStorage.getItem(KEY) === "rows" ? "rows" : "chat"
    } catch {
      return "chat"
    }
  })
  const setLayout = useCallback((v: "chat" | "rows") => {
    set(v)
    try {
      localStorage.setItem(KEY, v)
    } catch {
      /* a browser that refuses storage keeps the choice for this visit */
    }
  }, [])
  return [layout, setLayout]
}
