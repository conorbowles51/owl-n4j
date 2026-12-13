import { lazy, Suspense, type ComponentProps } from "react"

const Inner = lazy(() => import("./AddToReport").then((m) => ({ default: m.AddToReport })))

/** "Add to report", loaded only when a screen shows it, so it adds nothing to the app's first download. */
export function AddToReport(props: ComponentProps<typeof Inner>) {
  return (
    <Suspense fallback={null}>
      <Inner {...props} />
    </Suspense>
  )
}
