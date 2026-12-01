import { scroll } from "framer-motion"

const vertex = `
attribute vec2 position;
varying vec2 uv;
void main() {
  uv = position * 0.5 + 0.5;
  gl_Position = vec4(position, 0.0, 1.0);
}`

// A narrow interference band follows the reader's scroll across the refracting wells.
const fragment = `
precision mediump float;
varying vec2 uv;
uniform float progress;
void main() {
  float axis = uv.x * 0.75 + uv.y * 0.38;
  float offset = axis - mix(0.13, 1.06, progress);
  float envelope = exp(-85.0 * offset * offset);
  float contour = pow(0.5 + 0.5 * cos(82.0 * offset + sin(uv.y * 7.0)), 4.0);
  vec3 light = mix(vec3(0.64, 0.85, 0.80), vec3(1.0, 0.65, 0.31), contour);
  gl_FragColor = vec4(light, envelope * (0.045 + 0.20 * contour));
}`

export function startSweep(host: HTMLElement): (() => void) | undefined {
  const canvas = document.createElement("canvas")
  const gl = canvas.getContext("webgl", {
    alpha: true, antialias: false, depth: false, premultipliedAlpha: false, powerPreference: "low-power",
  })
  if (!gl) return

  const program = gl.createProgram()
  const buffer = gl.createBuffer()
  const shaders: WebGLShader[] = []
  function release() {
    gl!.deleteBuffer(buffer)
    gl!.deleteProgram(program)
    for (const shader of shaders) gl!.deleteShader(shader)
    canvas.remove()
    gl!.getExtension("WEBGL_lose_context")?.loseContext()
  }
  if (!program || !buffer) { release(); return }
  for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
    const shader = gl.createShader(type)
    if (!shader) { release(); return }
    shaders.push(shader)
    gl.shaderSource(shader, source)
    gl.compileShader(shader)
    gl.attachShader(program, shader)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { release(); return }
  gl.useProgram(program)
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
  const position = gl.getAttribLocation(program, "position")
  gl.enableVertexAttribArray(position)
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0)
  const uniform = gl.getUniformLocation(program, "progress")
  host.appendChild(canvas)
  let progress = 0
  function draw() {
    gl!.uniform1f(uniform, progress)
    gl!.drawArrays(gl!.TRIANGLES, 0, 3)
  }
  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5)
    canvas.width = Math.max(1, Math.round(host.clientWidth * dpr))
    canvas.height = Math.max(1, Math.round(host.clientHeight * dpr))
    gl!.viewport(0, 0, canvas.width, canvas.height)
    draw()
  }
  resize()
  const observer = new ResizeObserver(resize)
  observer.observe(host)
  const stop = scroll((value: number) => { progress = value; draw() }, {
    target: host, offset: ["start center", "end start"],
  })
  let active = true
  function dispose() {
    if (!active) return
    active = false
    observer.disconnect()
    stop()
    canvas.removeEventListener("webglcontextlost", dispose)
    release()
  }
  canvas.addEventListener("webglcontextlost", dispose)
  return dispose
}
