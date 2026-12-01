import { BoxGeometry, Color, CylinderGeometry, Float32BufferAttribute } from "three"
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js"
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js"
import { finishes, type Part } from "./geometry"

export function buildAssembly(parts: readonly Part[]) {
  const pieces = parts.map(({ size: [w, h, d], center, finish, round, yaw }) => {
    const blank = round ? new CylinderGeometry(0.5, 0.5, 1, 24).scale(w, h, d) :
      finish === "body" ? new RoundedBoxGeometry(w, h, d, 2, Math.min(0.08, h / 5)) : new BoxGeometry(w, h, d)
    const piece = blank.index ? blank.toNonIndexed() : blank
    if (piece !== blank) blank.dispose()
    piece.rotateY(yaw ?? 0).translate(...center)
    const color = new Color(finishes[finish][0])
    const colors = new Float32Array(piece.attributes.position.count * 3)
    for (let i = 0; i < colors.length; i += 3) color.toArray(colors, i)
    piece.setAttribute("color", new Float32BufferAttribute(colors, 3))
    return piece
  })
  const merged = mergeGeometries(pieces)
  pieces.forEach(piece => piece.dispose())
  return merged
}
