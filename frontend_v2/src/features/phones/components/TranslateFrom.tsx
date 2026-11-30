import { useQuery } from "@tanstack/react-query"
import { useId, useState } from "react"
import { Button } from "@/components/ui/button"
import { getTranslationLanguages } from "../api"

/**
 * Translate from a language the person names, for text the language identifier does not know (Haitian Creole is not
 * among its languages) or read wrongly. Only languages with a translation model on this server are offered.
 */
export function TranslateFrom({ busy, onAsk }: { busy: boolean; onAsk: (language: string) => void }) {
  const [open, setOpen] = useState(false)
  const [language, setLanguage] = useState("")
  const id = useId()
  const q = useQuery({ queryKey: ["phones", "translation-languages"], queryFn: getTranslationLanguages, enabled: open, staleTime: Infinity })
  if (!open) {
    return (
      <Button size="sm" variant="link" className="h-auto self-start p-0 text-xs" onClick={(e) => (e.stopPropagation(), setOpen(true))}>
        Translate from a language you choose
      </Button>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs" onClick={(e) => e.stopPropagation()}>
      <label htmlFor={id}>Translate from</label>
      <select id={id} className="rounded border bg-background px-1 py-0.5" value={language} onChange={(e) => setLanguage(e.target.value)}>
        <option value="">Choose a language</option>
        {(q.data ?? []).map((l) => (
          <option key={l.language} value={l.language}>
            {l.name}
          </option>
        ))}
      </select>
      <Button size="sm" variant="outline" className="h-6 px-2 text-xs" disabled={busy || !language} onClick={() => onAsk(language)}>
        Translate
      </Button>
      {q.isError && <p role="alert">The languages could not be loaded.</p>}
      {q.data && q.data.length === 0 && <p>No translation model is installed on this server.</p>}
    </div>
  )
}
