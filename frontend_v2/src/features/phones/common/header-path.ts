export const TOGETHER = "__together__"

/** The path of the same screen on another phone: the phone's id is swapped in place, anything after it is kept. */
export function swapPhoneInPath(pathname: string, from: string, to: string): string {
  const marker = `/phones/${from}`
  const at = pathname.indexOf(marker)
  if (at < 0) return pathname
  const rest = pathname.slice(at + marker.length)
  return `${pathname.slice(0, at)}/phones/${to}${rest}`
}
