import { Suspense, useEffect, useMemo, useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { useFinancialAccess } from "../../hooks/use-financial-access"
import { mattersResponse, mattersUrl, type Matter, type MattersResponse } from "../../lib/matters"
import { MatterBrief } from "../WhoseMoneyBrief"
import { WhoseMoney } from "../WhoseMoney"
import { StepBar } from "./StepBar"
import { LATER_STEPS, NOT_YET, REVIEW_STEPS, type ReviewStepKey } from "./steps"
import { Step3FollowMoney } from "./Step3FollowMoney"

const STEP_KEYS = new Set<string>(REVIEW_STEPS.map((s) => s.key))

function stored(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

function store(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // A browser that refuses storage keeps the step for this visit only.
  }
}

/** Steps a person finished: the brief and Who's who from what the matter holds; the later steps once they were
 * opened and left. */
function finished(matter: Matter | undefined, visited: Set<string>): Set<ReviewStepKey> {
  const done = new Set<ReviewStepKey>()
  if (!matter) return done
  if (matter.brief) done.add("brief")
  const roles = new Set(matter.roles.map((r) => r.role))
  if (roles.has("owner") && roles.has("trusted") && matter.accounts.length > 0) done.add("who")
  for (const key of visited) if (STEP_KEYS.has(key) && key !== "brief" && key !== "who") done.add(key as ReviewStepKey)
  return done
}

/** The Embezzlement review: one matter, seven steps. Every check runs on the whole production whatever the brief
 * says; the brief only groups what the checks found. */
export function EmbezzlementReview({ caseId }: { caseId: string }) {
  const { canEdit } = useFinancialAccess()
  const client = useQueryClient()
  const matters = useQuery({
    queryKey: ["financial-matters", caseId],
    queryFn: async () => mattersResponse.parse(await fetchAPI(mattersUrl(caseId))) as MattersResponse,
  })
  const list = matters.data?.matters ?? []
  const [chosen, setChosen] = useState("")
  const matter = list.find((m) => m.id === chosen) ?? list[0]
  const stepKey = `loupe-review-step:${caseId}`
  const [step, setStep] = useState<ReviewStepKey>(() => {
    const saved = stored(stepKey)
    return saved && STEP_KEYS.has(saved) ? (saved as ReviewStepKey) : "brief"
  })
  const visitedKey = `loupe-review-visited:${matter?.id ?? ""}`
  const [visited, setVisited] = useState<Set<string>>(new Set())
  useEffect(() => {
    setVisited(new Set((stored(visitedKey) ?? "").split(",").filter(Boolean)))
  }, [visitedKey])
  const done = useMemo(() => finished(matter, visited), [matter, visited])

  const choose = (next: ReviewStepKey) => {
    if (matter && next !== step) {
      const seen = new Set(visited)
      seen.add(step)
      setVisited(seen)
      store(visitedKey, [...seen].join(","))
    }
    setStep(next)
    store(stepKey, next)
  }

  const post = async (path: string, body: unknown) => {
    const result = await fetchAPI(mattersUrl(caseId, path), { method: "POST", body })
    await client.invalidateQueries({ queryKey: ["financial-matters", caseId] })
    return result
  }

  const Later = LATER_STEPS[step]
  return (
    <section data-guide="embezzlement-review" aria-labelledby="review-title" className="space-y-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="review-title" className="text-base font-semibold">
          Embezzlement review
        </h2>
        {list.length > 1 && (
          <select
            aria-label="Matter"
            className="h-8 rounded border bg-background px-2 text-sm"
            value={matter?.id ?? ""}
            onChange={(e) => setChosen(e.target.value)}
          >
            {list.map((m) => (
              <option key={m.id} value={m.id}>
                {m.title}
              </option>
            ))}
          </select>
        )}
      </div>
      <StepBar current={step} done={done} onChoose={choose} />
      {matters.isLoading && <p className="text-sm text-muted-foreground">Loading the matter…</p>}
      {matters.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          The matter could not be loaded. Reload the page to try again.
        </p>
      )}
      {matters.isSuccess && !matter && step !== "who" && (
        <p className="rounded border p-3 text-sm">
          No matter is started in this case yet. Start one on{" "}
          <button type="button" className="font-medium underline" onClick={() => choose("who")}>
            Who&apos;s who
          </button>
          : whose money it was, who was trusted with it, and which accounts are whose.
        </p>
      )}
      {step === "who" && <WhoseMoney caseId={caseId} />}
      {matter && step === "brief" && <MatterBrief caseId={caseId} matter={matter} canEdit={canEdit} post={post} />}
      {matter && step === "money" && <Step3FollowMoney caseId={caseId} matter={matter} canEdit={canEdit} />}
      {matter && Later && (
        <Suspense fallback={<p className="text-sm text-muted-foreground">Loading…</p>}>
          <Later caseId={caseId} matter={matter} canEdit={canEdit} />
        </Suspense>
      )}
      {matter && !Later && NOT_YET[step] && <p className="rounded border p-3 text-sm text-muted-foreground">{NOT_YET[step]}</p>}
    </section>
  )
}
