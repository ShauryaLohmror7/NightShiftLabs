import type { Action, ValidationIssue, WorkflowPlan } from "../../src/client/contracts.generated"
import { conditionText, diffActions, displayValue } from "./model"

export function ActionDetails({ action }: { action: Action }) {
  return <section className="plan-inspect" aria-label="Selected action">
    <small>{action.kind} action</small>
    <h3>{action.action_id}</h3>
    <dl>
      <dt>Operation</dt><dd><code>{action.operation}</code></dd>
      <dt>Requirements</dt><dd>{action.requirement_ids.join(", ") || "None listed"}</dd>
      {!!action.resources?.length && <><dt>Resources</dt><dd>{action.resources.join(", ")}</dd></>}
      {!!action.depends_on?.length && <><dt>After</dt><dd>{action.depends_on.join(", ")}</dd></>}
      {action.when && <><dt>Run if</dt><dd>{conditionText(action.when)}</dd></>}
      {action.repeat_until && <><dt>Repeat until</dt><dd>{conditionText(action.repeat_until)} · at most {action.max_iterations ?? 1} iteration(s)</dd></>}
      {action.window && <><dt>Time window</dt><dd>{action.window.earliest_s}–{action.window.latest_s} s from the {action.window.anchor_edge} of {action.window.anchor_action_id}</dd></>}
      {action.form && <><dt>Operator prompt</dt><dd>{action.form.prompt}</dd></>}
      {[["Parameters", action.parameters], ["Expected effects", action.expected_effects], ["Form schema", action.form?.fields_schema]].map(([label, value]) =>
        value && Object.keys(value).length > 0 ? <div className="plan-pair" key={String(label)}><dt>{String(label)}</dt><dd><code>{displayValue(value)}</code></dd></div> : null)}
    </dl>
  </section>
}

export function Issues({ issues, inspect, plan }: {
  issues: ValidationIssue[], inspect: (id: string) => void, plan: WorkflowPlan
}) {
  return <ul className="plan-issues">{issues.map((issue, index) => <li key={index}>
    <small className="plan-severity">{issue.severity}</small>
    <h3>{issue.rule_id}</h3>
    <dl><dt>Action</dt><dd>{issue.action_id && plan.actions.some(a => a.action_id === issue.action_id)
      ? <button className="plan-text-button" onClick={() => inspect(issue.action_id!)}>{issue.action_id}</button>
      : issue.action_id ?? "Plan-wide"}</dd>
      <dt>Expected</dt><dd>{displayValue(issue.expected)}</dd>
      <dt>Observed</dt><dd>{issue.actual === null ? "Unknown (null)" : displayValue(issue.actual)}</dd>
      <dt>Source</dt><dd><code>{issue.source_ref}</code></dd>
      <dt>Remediation</dt><dd>{issue.remediation}</dd>
    </dl>
  </li>)}</ul>
}

export function RevisionDiff({ plan, parent }: { plan: WorkflowPlan, parent?: WorkflowPlan }) {
  if (!plan.parent_version) return <p>This is the initial plan.</p>
  if (!parent) return <p>Parent version {plan.parent_version} is unavailable for comparison.</p>
  const changes = diffActions(parent, plan)
  return <>
    <p>Comparing <code>{parent.plan_version}</code> → <code>{plan.plan_version}</code></p>
    {changes.length ? <ul className="plan-changes">{changes.map(change =>
      <li key={change.id}><strong>{change.kind}</strong> <code>{change.id}</code>
        <div>{change.operation}</div>
        {change.fields.map(field => <dl key={field.key}>
          <dt>{field.key} before</dt><dd><code>{field.before}</code></dd>
          <dt>{field.key} after</dt><dd><code>{field.after}</code></dd>
        </dl>)}
      </li>)}</ul> : <p>Action definitions are unchanged.</p>}
  </>
}
