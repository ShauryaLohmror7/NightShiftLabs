import Link from "next/link"
import { PlateOptics } from "./plate-optics"

export default function Home() {
  return <section className="cover">
    <div className="cover-copy"><div className="overline">Scientific workflow studio</div>
      <h1>Nightshift</h1><p>Bring a protocol to the bench. Follow its checks, operator decisions and measurement evidence.</p>
      <Link className="primary" href="/studio">Open protocol studio</Link>
    </div>
    <figure className="optics"><PlateOptics/><figcaption>Microplate geometry <span>8 rows × 12 columns</span></figcaption></figure>
  </section>
}
