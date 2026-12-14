import { REVIEW_STEPS, type ReviewStepKey } from "./steps"

/** The review's seven steps. A finished step is green, the open one red, the rest plain. Every step can be opened
 * at any time: the order is a suggestion, never a gate. */
export function StepBar({
  current,
  done,
  onChoose,
}: {
  current: ReviewStepKey
  done: Set<ReviewStepKey>
  onChoose: (step: ReviewStepKey) => void
}) {
  return (
    <nav aria-label="Review steps" data-guide="embezzlement-steps" className="overflow-x-auto">
      <ol className="flex min-w-max items-center gap-1">
        {REVIEW_STEPS.map((step, i) => {
          const isCurrent = step.key === current
          const isDone = !isCurrent && done.has(step.key)
          const tone = isCurrent
            ? "border-red-600 bg-red-600 text-white"
            : isDone
              ? "border-emerald-600 bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
              : "border-border bg-background text-muted-foreground hover:text-foreground"
          return (
            <li key={step.key} className="flex items-center gap-1">
              {i > 0 && <span aria-hidden="true" className="h-px w-3 bg-border" />}
              <button
                type="button"
                aria-current={isCurrent ? "step" : undefined}
                onClick={() => onChoose(step.key)}
                className={`flex h-8 items-center gap-1.5 rounded-full border px-3 text-[13px] font-medium ${tone}`}
              >
                <span aria-hidden="true" className="tabular-nums">
                  {isDone ? "✓" : i + 1}
                </span>
                {step.label}
                {isDone && <span className="sr-only"> (finished)</span>}
              </button>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
