import { useNavigate } from "react-router-dom"
import { ArrowRight } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { LEVELS } from "./objectives"
import { addressOf } from "./steps"

/** Guide → Field test: every objective with where to start and a link to its screen. It never shows an answer. */
export default function FieldTestList({ cases, onClose, onTour }: { cases: Record<string, string>; onClose: () => void; onTour: () => void }) {
  const navigate = useNavigate()
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="flex max-h-[85vh] w-[min(46rem,calc(100vw-1rem))] max-w-none flex-col gap-3 sm:max-w-none" data-testid="field-test-list">
        <DialogHeader>
          <DialogTitle>Field test</DialogTitle>
          <DialogDescription>Each objective opens the screen to start from, in your own copy of the case. Check your answers on the field test page.</DialogDescription>
        </DialogHeader>
        <Button size="sm" variant="outline" className="self-start" onClick={onTour}>Take the guided tour</Button>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto pr-1">
          {LEVELS.map((level) => (
            <section key={level.name} aria-label={`${level.name}: ${level.title}`}>
              <h3 className="text-sm font-semibold">{level.name}: {level.title}</h3>
              <ul className="mt-2 divide-y divide-border rounded-md border border-border">
                {level.items.map((o) => {
                  const at = addressOf(o.path, level.case, cases)
                  return (
                    <li key={o.id} className="flex flex-col gap-2 p-3 text-sm sm:flex-row sm:items-start" data-objective={o.id}>
                      <div className="min-w-0 flex-1">
                        <p className="font-medium">{o.title}</p>
                        <p className="mt-0.5 text-muted-foreground">{o.task}</p>
                        <p className="mt-1.5 text-xs"><span className="font-medium">Start here: </span>{o.start}</p>
                      </div>
                      {at && (
                        <Button size="sm" variant="outline" className="shrink-0 self-start" aria-label={`Open the screen for ${o.title}`}
                          onClick={() => { onClose(); navigate(at) }}>
                          Open <ArrowRight className="size-3.5" aria-hidden="true" />
                        </Button>
                      )}
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
