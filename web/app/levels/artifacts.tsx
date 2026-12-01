type Artifact = {
  label: string
  sha256: string
  href: string
  kind: string
  source: string
  counts?: { passed: number; failed: number; error: number; skipped: number }
}
export type ArtifactIndex = { revision: string; package: string; objects: Artifact[] }

export function DevelopmentArtifacts({ index, unreadable }: { index?: ArtifactIndex | null; unreadable?: boolean }) {
  if (unreadable) return <p role="alert">Development artifacts failed verification.</p>
  if (!index) return null
  return <details>
    <summary>Source, specification and local tests</summary>
    <p>Source revision <a href={`https://github.com/ShauryaLohmror7/NightShiftLabs/tree/${index.revision}/${index.package}`}>
      <code>{index.package} @ {index.revision.slice(0, 7)}</code></a></p>
    <ul>{index.objects.map(item => <li key={item.sha256}>
      <a href={item.href}>{item.label}</a>
      {item.counts && <small> · {item.counts.passed} passed · {item.counts.failed} failed · {item.counts.error} errors · {item.counts.skipped} skipped</small>}
    </li>)}</ul>
    <small>JUnit durations measure local development tests. Official timed runs use the organizer’s platform receipts.</small>
  </details>
}
