import { useMemo, useState } from "react"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { BOX_GROUPS, boxOf, findItem, groupOf, itemAtBox, rowsOf, type Group, type Reading } from "./reading"

/** What both viewers share: the list, the chosen item, and the switches of the boxes. */
export function useChosen(reading: Reading | null | undefined, caseId: string | undefined, initialBox?: readonly number[]) {
  const { canEdit } = useCasePermissions(useCase(caseId ?? "").data)
  const asked = useMemo(() => (reading && initialBox ? itemAtBox(reading, initialBox) : null), [reading, initialBox])
  const [picked, setPicked] = useState<string | null | undefined>(undefined)
  const [boxesOn, setBoxesOn] = useState<ReadonlySet<Group>>(new Set(BOX_GROUPS))
  const chosen = picked === undefined ? asked : picked
  const rows = useMemo(() => (reading ? rowsOf(reading) : []), [reading])
  const boxCounts = useMemo(() => {
    const counts = new Map<Group, number>()
    for (const group of BOX_GROUPS) {
      const count = (reading?.layers ?? []).filter((layer) => groupOf(layer) === group).flatMap((layer) => layer.items).filter(boxOf).length
      if (count) counts.set(group, count)
    }
    return counts
  }, [reading])
  const toggleBoxes = (group: Group) => setBoxesOn((before) => { const next = new Set(before); if (!next.delete(group)) next.add(group); return next })
  return { canEdit, rows, chosen, choose: setPicked, found: reading && chosen ? findItem(reading, chosen) : null, boxesOn, boxCounts, toggleBoxes }
}
