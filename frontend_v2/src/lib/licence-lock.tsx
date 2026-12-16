import { createRoot } from "react-dom/client"
import { LicenceLockedScreen } from "@/components/licence-locked-screen"
import type { LicenceStatus } from "@/components/licence-locked-screen"

let shown = false

/** The API answered 423: Loupe's licence is not valid. Covers the page with the reason until it is valid again. */
export async function showLicenceLocked() {
  if (shown) return
  shown = true
  const status = await licenceStatus()
  // Exports stay open after expiry on some licences, and need a sign-in first.
  if (!status?.locked || (status.export_open && window.location.pathname === "/login")) {
    shown = false
    return
  }
  const host = document.createElement("div")
  document.body.append(host)
  document.getElementById("root")?.setAttribute("inert", "")
  createRoot(host).render(<LicenceLockedScreen first={status} read={licenceStatus} onOpen={() => window.location.reload()} />)
}

async function licenceStatus(): Promise<LicenceStatus | null> {
  try {
    const answer = await fetch("/api/licence/status", { cache: "no-store" })
    return answer.ok ? ((await answer.json()) as LicenceStatus) : null
  } catch {
    return null
  }
}
