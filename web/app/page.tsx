import Image from "next/image"
import Link from "next/link"
import localFont from "next/font/local"
import spec from "../../contracts/v1/fixtures/ExperimentSpec.json"
import plan from "../../contracts/v1/fixtures/WorkflowPlan.json"
import snapshot from "../../contracts/v1/fixtures/LabState.json"
import { LandingRuns } from "./landing-runs"
import { PlateOptics } from "./plate-optics"

const lobster = localFont({ src: "../public/landing/lobster.ttf", display: "swap", weight: "400" })

export default function Home() {
  const carrier = snapshot.resource_states["reader.carrier"]
  return (
    <article className="landing">
      <section className="cover" aria-labelledby="cover-title">
        <div className="cover-inner">
          <div className="cover-copy">
            <p className="overline cover-kicker">Scientific workflow studio</p>
            <h1 id="cover-title" className={lobster.className} translate="no">Nightshift</h1>
            <p className="cover-intro">Bring a written protocol to the bench. Trace each instrument action back to its source.</p>
            <div className="cover-actions">
              <Link className="primary" href="/studio">Open protocol studio <span aria-hidden="true">↗</span></Link>
              <a className="cover-index" href="#field-notes">Explore the method <span aria-hidden="true">↓</span></a>
            </div>
          </div>
          <figure className="optics">
            <div className="optics-frame">
              <div className="optics-image">
                <Image src="/landing/microplate.webp" alt="Oblique view of clear microplate wells catching amber light"
                  width={1672} height={941} sizes="(max-width: 760px) 100vw, 55vw" preload unoptimized />
                <PlateOptics />
              </div>
            </div>
            <figcaption className="optics-caption">
              <span>Microplate optics</span><span>Illustrative study</span>
            </figcaption>
          </figure>
        </div>
      </section>
      <LandingRuns />
      <section id="field-notes" className="method" aria-labelledby="method-title">
        <div className="method-heading">
          <p className="overline">Method notes <span aria-hidden="true">/</span> Local mock</p>
          <h2 id="method-title">Follow one<br /> instruction.</h2>
          <p>A reader-carrier example from the studio’s local fixtures.</p>
          <Link className="text-link" href="/demo">Inspect the fixtures <span aria-hidden="true">↗</span></Link>
        </div>
        <ol className="method-stages">
          <li>
            <h3>The written protocol</h3>
            <blockquote>“{spec.protocol_text}”</blockquote>
          </li>
          <li>
            <h3>The planned action</h3>
            <code translate="no">{plan.actions[0].operation}</code>
            <p>The plan assigns this action to the {plan.actions[0].resources[0]} and links it to the original instruction.</p>
          </li>
          <li>
            <h3>The workcell record</h3>
            <dl className="record">
              <div><dt>Connection</dt><dd>{snapshot.connection}</dd></div>
              <div><dt>Carrier position</dt><dd>{carrier ?? "unknown"}</dd></div>
            </dl>
            <p>The last observation is stale. Confirming retraction requires fresh evidence from the reader.</p>
            <Link className="text-link" href="/lab">View the workcell <span aria-hidden="true">↗</span></Link>
          </li>
        </ol>
      </section>
    </article>
  )
}
