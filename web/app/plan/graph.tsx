"use client"

import {
  Background, BaseEdge, Controls, EdgeLabelRenderer, Handle, MarkerType, Position, ReactFlow,
  type Edge, type EdgeProps, type Node, type NodeProps,
} from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import { graphModel } from "./model"
import type { Action, ValidationIssue, WorkflowPlan } from "../../src/client/contracts.generated"

type ActionNode = Node<{
  action: Action
  issues: ValidationIssue[]
  inspect: (id: string) => void
}, "action">

function ActionCard({ data, selected }: NodeProps<ActionNode>) {
  const { action, issues, inspect } = data
  return <>
    <Handle type="target" position={Position.Top} />
    <button className="plan-node nodrag" aria-pressed={selected} data-issue={issues.length > 0}
      onClick={() => inspect(action.action_id)}>
      <small>{action.kind}</small>
      <strong>{action.action_id}</strong>
      <code>{action.operation}</code>
      {issues.length > 0 && <span className="plan-severity">{[...new Set(issues.map(i => i.severity))].join(" · ")}</span>}
    </button>
    <Handle type="source" position={Position.Bottom} />
    {action.repeat_until && <>
      <Handle type="source" id="repeat-out" position={Position.Right} style={{ top: "68%" }} />
      <Handle type="target" id="repeat-in" position={Position.Right} style={{ top: "32%" }} />
    </>}
  </>
}

function RepeatEdge({ sourceX, sourceY, targetX, targetY, markerEnd, label }: EdgeProps) {
  const right = Math.max(sourceX, targetX) + 70
  return <>
    <BaseEdge path={`M ${sourceX} ${sourceY} C ${right} ${sourceY + 18}, ${right} ${targetY - 18}, ${targetX} ${targetY}`}
      markerEnd={markerEnd} />
    <EdgeLabelRenderer><span className="plan-loop-label" style={{
      transform: `translate(0,-50%) translate(${right - 12}px,${(sourceY + targetY) / 2}px)`,
    }}>{label}</span></EdgeLabelRenderer>
  </>
}

const nodeTypes = { action: ActionCard }
const edgeTypes = { repeat: RepeatEdge }

export default function PlanGraph({ plan, issues, selected, inspect }: {
  plan: WorkflowPlan
  issues: ValidationIssue[]
  selected?: string
  inspect: (id: string) => void
}) {
  let model: ReturnType<typeof graphModel>
  try { model = graphModel(plan) }
  catch (error) {
    return <p role="alert">{error instanceof Error && error.message} Use the action list to inspect this version.</p>
  }
  const nodes: ActionNode[] = model.nodes.map(({ action, position }) => ({
    id: action.action_id, type: "action", position, selected: selected === action.action_id,
    data: { action, issues: issues.filter(i => i.action_id === action.action_id), inspect },
  }))
  const edges: Edge[] = model.edges.map(e => ({
    id: JSON.stringify([e.source, e.target]), source: e.source, target: e.target,
    type: e.loop ? "repeat" : "smoothstep",
    sourceHandle: e.loop ? "repeat-out" : undefined, targetHandle: e.loop ? "repeat-in" : undefined,
    label: e.loop ? `Repeat ≤ ${plan.actions.find(a => a.action_id === e.target)?.max_iterations ?? 1}` : e.label,
    ariaLabel: e.label, style: e.conditional ? { strokeDasharray: "5 3", stroke: "#9b441e" } : undefined,
    markerEnd: { type: MarkerType.ArrowClosed }, labelBgStyle: { fill: "#f6f4ed" },
  }))
  return <div className="plan-canvas" role="region" aria-label="Workflow graph">
    <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
      fitView fitViewOptions={{ padding: 0.3, maxZoom: 1 }} minZoom={0.05} nodesDraggable={false}
      nodesConnectable={false} elementsSelectable={false} nodesFocusable={false} edgesFocusable={false}
      zoomOnScroll={false} preventScrolling={false}>
      <Background color="#a6b8b2" gap={18} size={1} />
      <Controls showInteractive={false} fitViewOptions={{ padding: 0.3, maxZoom: 1 }} />
    </ReactFlow>
  </div>
}
