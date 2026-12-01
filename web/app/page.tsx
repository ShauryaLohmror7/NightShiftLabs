import Image from "next/image"
import Link from "next/link"
import {Activity, ArrowRight, ArrowUpRight, FlaskConical, RadioTower} from "lucide-react"
import {LandingRuns} from "./landing-runs"
import {PlateOptics} from "./plate-optics"
import styles from "./home.module.css"

export default function Home() {
  return <article className={styles.home}>
    <section className={styles.hero} aria-labelledby="cover-title">
      <figure className={styles.art}>
        <Image src="/landing/microplate-three-quarter.webp" alt="Clear 96-well microplate viewed from above its front-right corner on a dark teal bench"
          width={1044} height={670} sizes="(max-width: 760px) 96vw, 56vw" preload/>
        <PlateOptics/>
        <figcaption>Microplate optics <span> / </span> Illustration</figcaption>
      </figure>
      <div className={styles.copy}>
        <p className={styles.eyebrow}><span/>Scientific workbench</p>
        <h1 id="cover-title">Put protocols<br/>to the <em>test.</em></h1>
        <p className={styles.intro}>Rehearse faults in ChaosLab. Follow plates, instruments and operator decisions as a run unfolds.</p>
        <div className={styles.actions}>
          <Link className={styles.primary} href="/chaos?practice=f97cf6ff-f3da-4262-91fa-360f9eee2223"><Activity size={18}/>Open ChaosLab<ArrowRight size={16}/></Link>
          <Link className={styles.secondary} href="/lab"><RadioTower size={17}/>Mission Control</Link>
        </div>
        <Link className={styles.studio} href="/studio"><FlaskConical size={15}/> Start a protocol in Studio <ArrowUpRight size={14}/></Link>
      </div>

    </section>
    <LandingRuns/>
  </article>
}
