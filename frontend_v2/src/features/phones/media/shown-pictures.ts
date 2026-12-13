import { useCallback, useSyncExternalStore } from "react"

/**
 * Which blurred pictures and videos this person has shown, in this tab (03 section 8.3; the call notes of 13 Dec:
 * "once unblurred, user must be able to re-blur"). One store for every screen, so a picture shown in the chat's files
 * is shown in its message too, and one blurred again stays blurred on every screen until the person shows it again.
 *
 * Opening a picture shows it where the screens do that (the media grid, the chat's files): an "opened" reveal. A
 * picture the person blurred again stays blurred when it is opened again; only pressing Show shows it.
 */
const shown = new Set<string>()
const blurredAgain = new Set<string>()
const listeners = new Set<() => void>()
let version = 0

const key = (caseId: string, fileUid: string) => `${caseId}:${fileUid}`

function changed() {
  version += 1
  for (const l of listeners) l()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** Show a picture. ``opened``: shown because it was opened, which leaves a picture blurred again as it is. */
export function showPicture(caseId: string, fileUid: string, opened = false) {
  const k = key(caseId, fileUid)
  if (opened && blurredAgain.has(k)) return
  if (shown.has(k) && !blurredAgain.has(k)) return
  blurredAgain.delete(k)
  shown.add(k)
  changed()
}

/** Blur a shown picture again, until the person shows it again. */
export function blurPicture(caseId: string, fileUid: string) {
  const k = key(caseId, fileUid)
  if (!shown.has(k) && blurredAgain.has(k)) return
  shown.delete(k)
  blurredAgain.add(k)
  changed()
}

/** For tests: forget every choice. */
export function resetShownPictures() {
  shown.clear()
  blurredAgain.clear()
  changed()
}

/** Whether each picture shows, and the two actions; re-renders when any choice changes. */
export function useShownPictures(caseId: string) {
  useSyncExternalStore(subscribe, () => version)
  return {
    isShown: useCallback((fileUid: string | null | undefined) => !!fileUid && shown.has(key(caseId, fileUid)), [caseId]),
    show: useCallback((fileUid: string | null | undefined, opened = false) => { if (fileUid) showPicture(caseId, fileUid, opened) }, [caseId]),
    blur: useCallback((fileUid: string | null | undefined) => { if (fileUid) blurPicture(caseId, fileUid) }, [caseId]),
  }
}
