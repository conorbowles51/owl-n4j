import { lazy, Suspense } from "react"

/**
 * The Translations card on Set up (pd-trust D; pd-trans owns the behaviour and the card's insides). pd-trans exports
 * TranslationSettingCard from features/phones/english/TranslationSetting.tsx; until that file is in the build this
 * card states today's behaviour, read-only, so Set up never waits on it.
 */
type Card = { TranslationSettingCard: (p: { caseId: string; canEdit?: boolean }) => React.ReactNode }
const FOUND = import.meta.glob<Card>("/src/features/phones/english/TranslationSetting.tsx")
const loader = Object.values(FOUND)[0]
const Theirs = loader ? lazy(() => loader().then((m) => ({ default: m.TranslationSettingCard }))) : null

export function TranslationSetting({ caseId, canEdit }: { caseId: string; canEdit: boolean }) {
  return (
    <section aria-labelledby="setup-translations" className="rounded-xl border bg-card p-4" data-testid="setup-translations">
      <h2 id="setup-translations" className="text-[15px] font-semibold">Translations</h2>
      {Theirs ? (
        <Suspense fallback={<p role="status" className="mt-1 text-[13px] text-muted-foreground">Loading the translation setting</p>}>
          <Theirs caseId={caseId} canEdit={canEdit} />
        </Suspense>
      ) : (
        <p className="mt-1 text-[13px] leading-relaxed">
          Every message in another language is translated into English as each phone is read, at no charge. English always sits beside the original, never in its place.
        </p>
      )}
    </section>
  )
}
