type Artifact = {
  label: string
  sha256: string
  href: string
  kind: string
  source: string
  group?: "review" | "controller"
  run_id?: string
  outcome?: string
  counts?: { passed: number; failed: number; error: number; skipped: number }
}
export type ArtifactIndex = { revision: string; package: string; objects: Artifact[] }

export function DevelopmentArtifacts({ index, unreadable }: { index?: ArtifactIndex | null; unreadable?: boolean }) {
  if (unreadable) return <p role="alert">Development artifacts failed verification.</p>
  if (!index) return null
  const review = index.objects.filter(item => item.group === "review")
  const controller = index.objects.filter(item => item.group === "controller")
  const renderLinks = (items: Artifact[]) => <ul>{items.map(item => <li key={item.sha256}>
    <a href={item.href}>{item.label}</a>
    {item.outcome && <small> · {item.outcome}</small>}
    {item.run_id && <small> · run <code>{item.run_id}</code></small>}
    {item.counts && <small> · {item.counts.passed} passed · {item.counts.failed} failed · {item.counts.error} errors · {item.counts.skipped} skipped</small>}
  </li>)}</ul>
  return <details>
    <summary>Source, specification and local tests</summary>
    <p>Source revision <a href={`https://github.com/ShauryaLohmror7/NightShiftLabs/tree/${index.revision}/${index.package}`}>
      <code>{index.package} @ {index.revision.slice(0, 7)}</code></a></p>
    {renderLinks(index.objects.filter(item => !item.group))}
    {review.length > 0 && <><h4>Installed-package review</h4>{renderLinks(review)}</>}
    {controller.length > 0 && <><h4>Controller-linked evidence</h4>{renderLinks(controller)}</>}
    <small>JUnit durations measure local development tests. Official timed runs use the organizer’s platform receipts.</small>
  </details>
}
