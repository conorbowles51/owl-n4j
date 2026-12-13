import { EXPORT_LANGUAGES, type ExportLanguage } from "./export-language"

/** The language choice of a chat's PDF export (cf-trans D); the choices and their words are in export-language.ts. */
export function ExportLanguageChoice({ value, onChange, disabled, name = "export-language" }: { value: ExportLanguage; onChange: (v: ExportLanguage) => void; disabled?: boolean; name?: string }) {
  return (
    <fieldset className="flex flex-col gap-1 text-xs" disabled={disabled} data-testid="export-language">
      <legend className="mb-0.5 font-medium">Language</legend>
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {EXPORT_LANGUAGES.map((l) => (
          <label key={l.value} className="flex items-center gap-1">
            <input type="radio" name={name} checked={value === l.value} onChange={() => onChange(l.value)} /> {l.words}
          </label>
        ))}
      </div>
      <p className="text-muted-foreground">
        {value === "original"
          ? "The messages as written. The cover says how many have English that is not printed."
          : "English a person corrected prints as corrected, marked with a pencil and listed at the end with who corrected it. A message with no English prints as written and says so."}
      </p>
    </fieldset>
  )
}
