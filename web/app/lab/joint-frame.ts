import type { Frame } from "./projection"
import type { JointSample } from "./joint-reading"

// A newer sampled rail or jaw supersedes an older named pose or gripper receipt.
// Expiring the sample must not make the older robot position appear current again.
export function reconcileJointFrame(frame: Frame, sample?: JointSample): Frame {
  if (!sample) return frame
  const older = (time?: number) => time === undefined || time <= sample.time
  const robot = older(frame.robot.lastObserved?.atMs) ?
    { ...frame.robot, location: null, status: "stale" as const, samples: [] } : frame.robot
  const suppress = (field: NonNullable<Frame["resources"]>[number]) =>
    ["robot.pose","robot.gripper","robot.gripper_width_mm"].includes(field.key) && older(field.evidence?.atMs) ?
      { ...field, status: "stale", value: null } : field
  return { ...frame, robot, resources: frame.resources?.map(suppress), gripper: frame.gripper && suppress(frame.gripper) }
}
