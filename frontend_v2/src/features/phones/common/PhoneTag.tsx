import { cn } from "@/lib/cn"
import { phoneMark } from "../lib/phone-palette"
import { PhoneShape } from "../ui/PhoneChip"
import { colourIndex, OWNER_NOT_KNOWN, OWNER_SUGGESTED, type TaggedPhone } from "./phone-tag"

/**
 * The phone tag (pd-found A): the phone's colour and shape, its short tag "PH1", then the owner's name (or a person's
 * name for the phone, or "owner not known"). The tag words always carry the meaning; colour and shape only help the
 * eye, so the tag reads the same in print, to a screen reader and to someone who cannot tell the colours apart.
 * Hover shows the phone's full label. ``tagOnly`` keeps "PH1" alone where the name is already on the line.
 */
export function PhoneTag({ phone, tagOnly, className, title }: { phone: TaggedPhone; tagOnly?: boolean; className?: string; title?: string }) {
  const mark = phoneMark(colourIndex(phone))
  return (
    <span
      className={cn("inline-flex min-w-0 max-w-full items-center gap-1.5 whitespace-nowrap text-sm", className)}
      data-phone-tag={phone.tag}
      title={title ?? phone.label}
    >
      <span
        className="inline-flex shrink-0 items-center gap-1 rounded border px-1.5 py-px text-xs font-semibold text-foreground"
        style={{ borderColor: `color-mix(in srgb, ${mark.dark} 60%, transparent)`, backgroundColor: `color-mix(in srgb, ${mark.dark} 14%, transparent)` }}
      >
        <PhoneShape index={colourIndex(phone)} className="size-3" />
        {phone.tag}
      </span>
      {!tagOnly && (
        <span className={cn("min-w-0 truncate", !phone.name && "text-muted-foreground")} title={phone.name && !phone.confirmed ? OWNER_SUGGESTED : undefined}>
          {phone.name ? `${phone.name}${phone.confirmed ? "" : "?"}` : OWNER_NOT_KNOWN}
        </span>
      )}
    </span>
  )
}
