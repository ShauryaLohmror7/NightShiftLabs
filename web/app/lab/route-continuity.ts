import {sampleRoute, type RecordedTransfer, type RouteSample} from "./transfer-replay"

export type TimedRoute = RouteSample & {endSequence?:number; startAt?:number; heldAt?:number; reducedSite?:string}

export function retainedRoute(transfer:RecordedTransfer, now:number):TimedRoute | null {
  const sample=sampleRoute(transfer,Math.min(now,transfer.ended))
  if(!sample) return null
  return {...sample,endSequence:transfer.endSequence,startAt:transfer.started,reducedSite:now<transfer.placed ? transfer.fromNest : transfer.toNest,heldAt:now>=transfer.ended ? transfer.ended : undefined}
}
