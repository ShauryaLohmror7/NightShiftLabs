import { CaptureView } from "./view"

export default async function CapturePage({ params }: { params: Promise<{ level: string; id: string }> }) {
  const { level, id } = await params
  return <section className="workspace"><p className="overline">Platform recording · Level {level}</p>
    <h1>Run evidence</h1><CaptureView key={level + id} level={level} id={id}/></section>
}
