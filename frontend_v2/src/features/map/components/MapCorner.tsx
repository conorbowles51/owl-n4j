/** The map's bottom-left column: the phone positions card above the legend. Both used to be pinned to the same corner,
 * so with phones on the legend opened over the card (showcase case, 23 Dec). */
export function MapCorner({ children }: { children: React.ReactNode }) {
  return (
    <div data-testid="map-corner" className="pointer-events-none absolute bottom-3 left-3 z-10 flex max-h-[calc(100%-4rem)] max-w-[calc(100%-1.5rem)] flex-col items-start gap-2">
      {children}
    </div>
  )
}
