// Zero-dependency WebGL2 3D Viewport for Piaf PLM Explorer
// Supports binary & ASCII STL meshes, box/cylinder primitives, studio lighting,
// GPU color-ID picking, orbit/pan/zoom, X-Ray shell, explode vectors, and step highlighting.

function hexToRgb(hex = "#9aa0aa") {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}

// Map FreeCAD (X=width, Y=front->back, Z=bottom->top) -> WebGL Y-up (+Z = front)
function fcToGl(x, y, z) {
  return [x, z - 40.0, 22.0 - y];
}
function fcVecToGl(x, y, z) {
  return [x, z, -y];
}

export function parseStlBuffer(arrayBuffer) {
  const view = new DataView(arrayBuffer);
  const len = arrayBuffer.byteLength;
  const isBinary = len >= 84 && 84 + view.getUint32(80, true) * 50 === len;

  if (isBinary) {
    const count = view.getUint32(80, true);
    const positions = new Float32Array(count * 9);
    const normals = new Float32Array(count * 9);
    let off = 84;
    for (let i = 0; i < count; i++) {
      off += 12; // recompute face normal after axis transform for guaranteed correctness
      const v0 = fcToGl(view.getFloat32(off, true), view.getFloat32(off + 4, true), view.getFloat32(off + 8, true)); off += 12;
      const v1 = fcToGl(view.getFloat32(off, true), view.getFloat32(off + 4, true), view.getFloat32(off + 8, true)); off += 12;
      const v2 = fcToGl(view.getFloat32(off, true), view.getFloat32(off + 4, true), view.getFloat32(off + 8, true)); off += 12;
      off += 2;

      const ax = v1[0] - v0[0], ay = v1[1] - v0[1], az = v1[2] - v0[2];
      const bx = v2[0] - v0[0], by = v2[1] - v0[1], bz = v2[2] - v0[2];
      let nx = ay * bz - az * by;
      let ny = az * bx - ax * bz;
      let nz = ax * by - ay * bx;
      const nl = Math.hypot(nx, ny, nz) || 1;
      nx /= nl; ny /= nl; nz /= nl;

      const base = i * 9;
      positions[base] = v0[0]; positions[base + 1] = v0[1]; positions[base + 2] = v0[2];
      positions[base + 3] = v1[0]; positions[base + 4] = v1[1]; positions[base + 5] = v1[2];
      positions[base + 6] = v2[0]; positions[base + 7] = v2[1]; positions[base + 8] = v2[2];
      for (let k = 0; k < 3; k++) {
        normals[base + k * 3] = nx;
        normals[base + k * 3 + 1] = ny;
        normals[base + k * 3 + 2] = nz;
      }
    }
    return { positions, normals, vertexCount: count * 3 };
  }

  // ASCII STL fallback
  const text = new TextDecoder().decode(arrayBuffer);
  const verts = [];
  for (const raw of text.split(/\r?\n/)) {
    const l = raw.trim();
    if (l.startsWith("vertex ")) {
      const p = l.split(/\s+/);
      verts.push(fcToGl(Number(p[1]), Number(p[2]), Number(p[3])));
    }
  }
  const count = Math.floor(verts.length / 3);
  const positions = new Float32Array(count * 9);
  const normals = new Float32Array(count * 9);
  for (let i = 0; i < count; i++) {
    const v0 = verts[i * 3], v1 = verts[i * 3 + 1], v2 = verts[i * 3 + 2];
    const ax = v1[0] - v0[0], ay = v1[1] - v0[1], az = v1[2] - v0[2];
    const bx = v2[0] - v0[0], by = v2[1] - v0[1], bz = v2[2] - v0[2];
    let nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
    const nl = Math.hypot(nx, ny, nz) || 1;
    nx /= nl; ny /= nl; nz /= nl;
    const base = i * 9;
    positions.set(v0, base); positions.set(v1, base + 3); positions.set(v2, base + 6);
    for (let k = 0; k < 3; k++) normals.set([nx, ny, nz], base + k * 3);
  }
  return { positions, normals, vertexCount: count * 3 };
}

export function buildPrimitiveGeometry(model) {
  const [sx, sy, sz] = model.size;
  const [cx, cy, cz] = model.center;
  const rot = (model.rotation ?? [0, 0, 0]).map((d) => (d * Math.PI) / 180);

  const rawTris = [];
  if (model.shape === "box") {
    const hx = sx / 2, hy = sy / 2, hz = sz / 2;
    const faces = [
      // +X, -X, +Y, -Y, +Z, -Z in FreeCAD local coords
      [[hx,-hy,-hz],[hx,hy,-hz],[hx,hy,hz],[hx,-hy,hz]],
      [[-hx,hy,-hz],[-hx,-hy,-hz],[-hx,-hy,hz],[-hx,hy,hz]],
      [[-hx,hy,-hz],[hx,hy,-hz],[hx,hy,hz],[-hx,hy,hz]],
      [[hx,-hy,-hz],[-hx,-hy,-hz],[-hx,-hy,hz],[hx,-hy,hz]],
      [[-hx,-hy,hz],[hx,-hy,hz],[hx,hy,hz],[-hx,hy,hz]],
      [[-hx,hy,-hz],[hx,hy,-hz],[hx,-hy,-hz],[-hx,-hy,-hz]],
    ];
    for (const [a, b, c, d] of faces) {
      rawTris.push([a, b, c], [a, c, d]);
    }
  } else {
    // cylinder along local Z of radius sx, height sz
    const segs = 20;
    const r = sx, hh = sz / 2;
    for (let i = 0; i < segs; i++) {
      const a0 = (i / segs) * Math.PI * 2;
      const a1 = ((i + 1) / segs) * Math.PI * 2;
      const x0 = Math.cos(a0) * r, y0 = Math.sin(a0) * r;
      const x1 = Math.cos(a1) * r, y1 = Math.sin(a1) * r;
      rawTris.push([[x0, y0, -hh], [x1, y1, -hh], [x1, y1, hh]]);
      rawTris.push([[x0, y0, -hh], [x1, y1, hh], [x0, y0, hh]]);
      rawTris.push([[0, 0, hh], [x0, y0, hh], [x1, y1, hh]]);
      rawTris.push([[0, 0, -hh], [x1, y1, -hh], [x0, y0, -hh]]);
    }
  }

  const [rx, ry, rz] = rot;
  const cxR = Math.cos(rx), sxR = Math.sin(rx);
  const cyR = Math.cos(ry), syR = Math.sin(ry);
  const czR = Math.cos(rz), szR = Math.sin(rz);

  function xform(p) {
    let [x, y, z] = p;
    // Rx
    let y1 = y * cxR - z * sxR, z1 = y * sxR + z * cxR; y = y1; z = z1;
    // Ry
    let x1 = x * cyR + z * syR; z1 = -x * syR + z * cyR; x = x1; z = z1;
    // Rz
    x1 = x * czR - y * szR; y1 = x * szR + y * czR; x = x1; y = y1;
    return fcToGl(x + cx, y + cy, z + cz);
  }

  const positions = new Float32Array(rawTris.length * 9);
  const normals = new Float32Array(rawTris.length * 9);
  for (let i = 0; i < rawTris.length; i++) {
    const v0 = xform(rawTris[i][0]);
    const v1 = xform(rawTris[i][1]);
    const v2 = xform(rawTris[i][2]);
    const ax = v1[0] - v0[0], ay = v1[1] - v0[1], az = v1[2] - v0[2];
    const bx = v2[0] - v0[0], by = v2[1] - v0[1], bz = v2[2] - v0[2];
    let nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
    const nl = Math.hypot(nx, ny, nz) || 1;
    nx /= nl; ny /= nl; nz /= nl;
    const base = i * 9;
    positions.set(v0, base); positions.set(v1, base + 3); positions.set(v2, base + 6);
    for (let k = 0; k < 3; k++) normals.set([nx, ny, nz], base + k * 3);
  }
  return { positions, normals, vertexCount: rawTris.length * 3 };
}

function buildHarnessGeometry(harness) {
  const pts = (harness.points ?? []).map((p) => fcToGl(p[0], p[1], p[2]));
  if (pts.length < 2) return null;

  const isRibbon = harness.kind === "ribbon";
  const ring = [];
  if (isRibbon) {
    // Rectangular cross-section: half-width along Y (FreeCAD Z), half-thickness along normal
    const hw = (harness.ribbon_width_mm ?? 12.5) / 2;
    const ht = Math.max(0.18, (harness.ribbon_thickness_mm ?? 0.2) / 2);
    ring.push([-ht, -hw], [ht, -hw], [ht, hw], [-ht, hw]);
  } else {
    const segs = 8;
    const r = Math.max(0.45, (harness.diameter_mm ?? 1.6) / 2);
    for (let i = 0; i < segs; i++) {
      const a = (i / segs) * Math.PI * 2;
      ring.push([Math.cos(a) * r, Math.sin(a) * r]);
    }
  }

  const rings = [];
  const norm3 = (v) => {
    const l = Math.hypot(v[0], v[1], v[2]) || 1;
    return [v[0] / l, v[1] / l, v[2] / l];
  };
  const cross3 = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

  for (let i = 0; i < pts.length; i++) {
    const prev = pts[Math.max(0, i - 1)];
    const next = pts[Math.min(pts.length - 1, i + 1)];
    const T = norm3([next[0] - prev[0], next[1] - prev[1], next[2] - prev[2]]);

    // For flat ribbon (E-Ink FPC), align ribbon width with the 14.04°-tilted E-Ink/Motherboard plane!
    let up = isRibbon ? fcVecToGl(0, 0.242536, 0.970143) : Math.abs(T[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0];
    let N = norm3(cross3(up, T));
    let B = norm3(cross3(T, N));

    const rPts = ring.map(([u, v]) => [
      pts[i][0] + N[0] * u + B[0] * v,
      pts[i][1] + N[1] * u + B[1] * v,
      pts[i][2] + N[2] * u + B[2] * v,
    ]);
    rings.push(rPts);
  }

  const rn = ring.length;
  const tris = [];
  for (let i = 0; i < rings.length - 1; i++) {
    const r0 = rings[i];
    const r1 = rings[i + 1];
    for (let j = 0; j < rn; j++) {
      const jn = (j + 1) % rn;
      tris.push([r0[j], r1[j], r1[jn]], [r0[j], r1[jn], r0[jn]]);
    }
  }

  const positions = new Float32Array(tris.length * 9);
  const normals = new Float32Array(tris.length * 9);
  for (let i = 0; i < tris.length; i++) {
    const [v0, v1, v2] = tris[i];
    const ax = v1[0] - v0[0], ay = v1[1] - v0[1], az = v1[2] - v0[2];
    const bx = v2[0] - v0[0], by = v2[1] - v0[1], bz = v2[2] - v0[2];
    const n = norm3([ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx]);
    const base = i * 9;
    positions.set(v0, base); positions.set(v1, base + 3); positions.set(v2, base + 6);
    for (let k = 0; k < 3; k++) normals.set(n, base + k * 3);
  }
  return { positions, normals, vertexCount: tris.length * 3 };
}

// Minimal 4x4 matrix math (column-major)
function mat4Perspective(fovRad, aspect, near, far) {
  const f = 1 / Math.tan(fovRad / 2);
  const nf = 1 / (near - far);
  return new Float32Array([
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) * nf, -1,
    0, 0, 2 * far * near * nf, 0,
  ]);
}

function mat4LookAt(eye, target, up) {
  let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
  let zl = Math.hypot(zx, zy, zz) || 1; zx /= zl; zy /= zl; zz /= zl;
  let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
  let xl = Math.hypot(xx, xy, xz) || 1; xx /= xl; xy /= xl; xz /= xl;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([
    xx, yx, zx, 0,
    xy, yy, zy, 0,
    xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
    1,
  ]);
}

function mat4Mul(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      out[c * 4 + r] =
        a[0 * 4 + r] * b[c * 4 + 0] +
        a[1 * 4 + r] * b[c * 4 + 1] +
        a[2 * 4 + r] * b[c * 4 + 2] +
        a[3 * 4 + r] * b[c * 4 + 3];
    }
  }
  return out;
}

const VS_MAIN = `#version 300 es
in vec3 aPos;
in vec3 aNorm;
uniform mat4 uVP;
uniform vec3 uOffset;
out vec3 vNorm;
out vec3 vWorldPos;
void main() {
  vec3 wp = aPos + uOffset;
  vWorldPos = wp;
  vNorm = aNorm;
  gl_Position = uVP * vec4(wp, 1.0);
}`;

const FS_MAIN = `#version 300 es
precision highp float;
in vec3 vNorm;
in vec3 vWorldPos;
uniform vec3 uColor;
uniform float uAlpha;
uniform vec3 uEye;
uniform float uHighlight;
uniform bool uInk;
out vec4 outColor;
void main() {
  vec3 N = normalize(vNorm);
  if (!gl_FrontFacing) N = -N;
  vec3 V = normalize(uEye - vWorldPos);
  vec3 L1 = normalize(vec3(0.55, 0.85, 0.75));
  vec3 L2 = normalize(vec3(-0.7, 0.35, -0.6));
  float diff1 = max(dot(N, L1), 0.0) * 0.65;
  float diff2 = max(dot(N, L2), 0.0) * 0.25;
  float hemi = (N.y * 0.5 + 0.5) * 0.28 + 0.14;
  vec3 H = normalize(L1 + V);
  float spec = pow(max(dot(N, H), 0.0), 36.0) * 0.24;
  vec3 col = uColor * (hemi + diff1 + diff2) + vec3(spec);
  if (uHighlight > 0.5) {
    float rim = pow(1.0 - max(dot(N, V), 0.0), 2.2);
    col = mix(col, vec3(0.92, 0.34, 0.18), 0.28 + rim * 0.45);
  }
  if (uInk) {
    // Screen-space ink dots retain their print size as the camera moves.
    float noise = fract(52.982 * fract(dot(gl_FragCoord.xy, vec2(.06711, .005837))));
    float edge = pow(1.0 - clamp(dot(N,V), 0.0, 1.0), 4.0);
    float tone = dot(uColor, vec3(.299, .587, .114));
    float density = clamp(.72 - .39 * tone - .43 * diff1 - .5 * diff2 + .65 * edge, .035, .96);
    bool accent = uHighlight > .5 || (uColor.r > .88 && uColor.g < .48 && uColor.b < .2);
    vec3 paper = accent ? vec3(1.,.325,0.) : vec3(.953,.953,.937);
    col = noise < density * (accent ? .42 : 1.) ? vec3(.098,.102,.094) : paper;
  }
  outColor = vec4(col, uAlpha);
}`;

const VS_PICK = `#version 300 es
in vec3 aPos;
uniform mat4 uVP;
uniform vec3 uOffset;
void main() {
  gl_Position = uVP * vec4(aPos + uOffset, 1.0);
}`;

const FS_PICK = `#version 300 es
precision highp float;
uniform vec3 uPickColor;
out vec4 outColor;
void main() {
  outColor = vec4(uPickColor, 1.0);
}`;

function compileShader(gl, type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
    throw new Error(gl.getShaderInfoLog(s));
  }
  return s;
}

function createProgram(gl, vs, fs) {
  const p = gl.createProgram();
  gl.attachShader(p, compileShader(gl, gl.VERTEX_SHADER, vs));
  gl.attachShader(p, compileShader(gl, gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
    throw new Error(gl.getProgramInfoLog(p));
  }
  return p;
}

export class Viewport3D {
  constructor(canvas, onPick) {
    this.canvas = canvas;
    this.onPick = onPick;
    this.gl = canvas.getContext("webgl2", { antialias: true, alpha: true, preserveDrawingBuffer: true });
    if (!this.gl) throw new Error("WebGL2 not supported");

    const gl = this.gl;
    this.progMain = createProgram(gl, VS_MAIN, FS_MAIN);
    this.progPick = createProgram(gl, VS_PICK, FS_PICK);

    this.meshes = new Map(); // part_id -> { vao, pickVao, vertexCount }
    this.instances = [];     // { instance_id, part_id, step, baseOffset, explodeVec, color, opacity, visible, highlight }

    // Camera spherical state
    this.yaw = 0.58;
    this.pitch = 0.32;
    this.dist = 235;
    this.target = [0, 0, 0];
    this.explode = 0;
    this.xray = false;
    this.showCollisions = false;
    this.selectedPartId = null;
    this.selectedHarnessId = null;
    this.maxStep = null;     // null = show all steps
    this.activeStep = null;  // highlight parts introduced in this step
    this.hiddenParts = new Set();
    this.hiddenHarnesses = new Set();
    this.collisionBoxes = [];
    this.focusBox = null;

    this._initPickFbo();
    this._bindEvents();
    this._resize();
    window.addEventListener("resize", () => this._resize());
    this.render();
  }

  _initPickFbo() {
    const gl = this.gl;
    this.pickFbo = gl.createFramebuffer();
    this.pickTex = gl.createTexture();
    this.pickDepth = gl.createRenderbuffer();
  }

  _resizePickFbo(w, h) {
    const gl = this.gl;
    gl.bindTexture(gl.TEXTURE_2D, this.pickTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);

    gl.bindRenderbuffer(gl.RENDERBUFFER, this.pickDepth);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT16, w, h);

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.pickFbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.pickTex, 0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, this.pickDepth);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  _resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.floor(this.canvas.clientWidth * dpr));
    const h = Math.max(1, Math.floor(this.canvas.clientHeight * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
      this._resizePickFbo(w, h);
      this.render();
    }
  }

  _uploadGeometry(partId, geo) {
    const gl = this.gl;
    const posBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, geo.positions, gl.STATIC_DRAW);

    const normBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, normBuf);
    gl.bufferData(gl.ARRAY_BUFFER, geo.normals, gl.STATIC_DRAW);

    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const aPos = gl.getAttribLocation(this.progMain, "aPos");
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);

    const aNorm = gl.getAttribLocation(this.progMain, "aNorm");
    gl.bindBuffer(gl.ARRAY_BUFFER, normBuf);
    gl.enableVertexAttribArray(aNorm);
    gl.vertexAttribPointer(aNorm, 3, gl.FLOAT, false, 0, 0);

    const pickVao = gl.createVertexArray();
    gl.bindVertexArray(pickVao);
    const pPos = gl.getAttribLocation(this.progPick, "aPos");
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.enableVertexAttribArray(pPos);
    gl.vertexAttribPointer(pPos, 3, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);

    this.meshes.set(partId, { vao, pickVao, vertexCount: geo.vertexCount });
  }

  async loadBundle(bundle, assemblyId) {
    this.meshes.clear();
    this.instances = [];
    const asm = bundle.assemblies[assemblyId];
    if (!asm) return { triangles: 0, meshCount: 0 };

    // Collect unique parts that have a 3D model
    const partIds = new Set();
    for (const s of asm.steps) {
      for (const inst of s.instances) partIds.add(inst.part_id);
    }

    let totalTris = 0;
    await Promise.all(
      [...partIds].map(async (pid) => {
        const part = bundle.parts[pid];
        if (!part?.model) return;
        if (part.model.type === "stl" && part.asset_url) {
          const resp = await fetch(part.asset_url);
          if (!resp.ok) return;
          const buf = await resp.arrayBuffer();
          const geo = parseStlBuffer(buf);
          totalTris += geo.vertexCount / 3;
          this._uploadGeometry(pid, geo);
        } else if (part.model.type === "primitive") {
          const geo = buildPrimitiveGeometry(part.model);
          totalTris += geo.vertexCount / 3;
          this._uploadGeometry(pid, geo);
        } else if (part.model.type === "composite") {
          for (let si = 0; si < part.model.shapes.length; si++) {
            const sh = part.model.shapes[si];
            const geo = buildPrimitiveGeometry(sh);
            totalTris += geo.vertexCount / 3;
            this._uploadGeometry(`${pid}__${si}`, geo);
          }
        }
      })
    );

    for (const s of asm.steps) {
      for (const inst of s.instances) {
        const part = bundle.parts[inst.part_id];
        if (!part) continue;
        const pos = inst.transform?.position ?? [0, 0, 0];

        // Support per-instance 3D geometry (tapes, Kapton sheets, EVA pads placed at exact locations!)
        if (Array.isArray(inst.geometry) && inst.geometry.length > 0) {
          for (let gi = 0; gi < inst.geometry.length; gi++) {
            const sh = inst.geometry[gi];
            const key = `inst__${inst.instance_id}__${gi}`;
            const geo = buildPrimitiveGeometry(sh);
            totalTris += geo.vertexCount / 3;
            this._uploadGeometry(key, geo);
            this.instances.push({
              instance_id: key,
              mesh_key: key,
              part_id: inst.part_id,
              step: s.step,
              baseOffset: fcVecToGl(pos[0], pos[1], pos[2]),
              explodeVec: fcVecToGl(inst.explode_vec[0], inst.explode_vec[1], inst.explode_vec[2]),
              color: hexToRgb(sh.color ?? "#e11d48"),
              opacity: sh.opacity ?? 0.85,
              isShell: false,
            });
          }
          continue;
        }

        if (!part.model) continue;
        if (part.model.type === "composite") {
          for (let si = 0; si < part.model.shapes.length; si++) {
            const key = `${inst.part_id}__${si}`;
            if (!this.meshes.has(key)) continue;
            const sh = part.model.shapes[si];
            this.instances.push({
              instance_id: `${inst.instance_id}__${si}`,
              mesh_key: key,
              part_id: inst.part_id,
              step: s.step,
              baseOffset: fcVecToGl(pos[0], pos[1], pos[2]),
              explodeVec: fcVecToGl(inst.explode_vec[0], inst.explode_vec[1], inst.explode_vec[2]),
              color: hexToRgb(sh.color ?? part.model.color ?? "#9aa0aa"),
              opacity: sh.opacity ?? 1.0,
              isShell: false,
            });
          }
          continue;
        }
        if (!this.meshes.has(inst.part_id)) continue;
        this.instances.push({
          instance_id: inst.instance_id,
          mesh_key: inst.part_id,
          part_id: inst.part_id,
          step: s.step,
          baseOffset: fcVecToGl(pos[0], pos[1], pos[2]),
          explodeVec: fcVecToGl(inst.explode_vec[0], inst.explode_vec[1], inst.explode_vec[2]),
          color: hexToRgb(inst.color_override ?? part.model.color ?? "#9aa0aa"),
          opacity: part.model.opacity ?? 1.0,
          isShell: inst.part_id.startsWith("enclosure_body_") || inst.part_id.startsWith("backplate_pcabs"),
        });
      }
    }

    // Load 3D swept harnesses & FPC ribbons
    for (const h of asm.harnesses ?? []) {
      const geo = buildHarnessGeometry(h);
      if (!geo) continue;
      const key = `harness__${h.id}`;
      totalTris += geo.vertexCount / 3;
      this._uploadGeometry(key, geo);
      this.instances.push({
        instance_id: key,
        mesh_key: key,
        part_id: null,
        harness_id: h.id,
        step: h.id === "h_eink_fpc" ? 4 : 6,
        baseOffset: [0, 0, 0],
        explodeVec: h.id === "h_eink_fpc" ? fcVecToGl(-8, 12, 0) : fcVecToGl(0, 26, 0),
        color: hexToRgb(h.ok ? h.color : "#c42b2b"),
        opacity: 1.0,
        isShell: false,
      });
    }

    // Load collision / contact overlay bounding boxes from collision engine
    this.collisionBoxes = [];
    for (let ci = 0; ci < (asm.collisions?.pairs?.length ?? 0); ci++) {
      const cp = asm.collisions.pairs[ci];
      const key = `collision__${ci}`;
      const geo = buildPrimitiveGeometry({
        shape: "box",
        size: [
          Math.max(1.2, cp.overlap_bbox.size[0]),
          Math.max(1.2, cp.overlap_bbox.size[1]),
          Math.max(1.2, cp.overlap_bbox.size[2]),
        ],
        center: cp.overlap_bbox.center,
      });
      this._uploadGeometry(key, geo);
      this.collisionBoxes.push({
        mesh_key: key,
        color: hexToRgb(cp.status === "collision" ? "#e11d48" : "#f59e0b"),
        alpha: cp.status === "collision" ? 0.55 : 0.35,
      });
    }

    this._resize();
    this.render();
    return { triangles: Math.round(totalTris), meshCount: this.instances.length };
  }

  setCameraPreset(preset) {
    this.target = [0, 0, 0];
    this.dist = 235;
    if (preset === "iso") { this.yaw = 0.58; this.pitch = 0.32; }
    else if (preset === "front") { this.yaw = 0; this.pitch = 0.05; }
    else if (preset === "back") { this.yaw = Math.PI; this.pitch = 0.1; }
    else if (preset === "top") { this.yaw = 0; this.pitch = 1.48; }
    else if (preset === "side") { this.yaw = Math.PI / 2; this.pitch = 0.08; }
    this.render();
  }

  focusFeature(feat) {
    if (!feat || !feat.center || !feat.size) return;
    const key = "focus_feature__active";
    const geo = buildPrimitiveGeometry({
      shape: "box",
      size: [
        Math.max(1.4, feat.size[0] + 0.6),
        Math.max(1.4, feat.size[1] + 0.6),
        Math.max(1.4, feat.size[2] + 0.6),
      ],
      center: feat.center,
    });
    this._uploadGeometry(key, geo);
    this.focusBox = {
      mesh_key: key,
      color: hexToRgb("#06b6d4"),
      alpha: 0.52,
    };
    this.xray = true;
    this.target = fcToGl(feat.center[0], feat.center[1], feat.center[2]);
    const maxDim = Math.max(feat.size[0], feat.size[1], feat.size[2]);
    this.dist = Math.max(46, Math.min(130, maxDim * 4.2));
    // Aim camera from rear-iso if feature is in the rear half, else front-iso
    this.yaw = feat.center[1] > 26 ? Math.PI - 0.55 : 0.55;
    this.pitch = 0.32;
    this.render();
  }

  clearFocusFeature() {
    this.focusBox = null;
    this.render();
  }

  _getEyeAndVP() {
    const cp = Math.cos(this.pitch);
    const eye = [
      this.target[0] + Math.sin(this.yaw) * cp * this.dist,
      this.target[1] + Math.sin(this.pitch) * this.dist,
      this.target[2] + Math.cos(this.yaw) * cp * this.dist,
    ];
    const aspect = this.canvas.width / Math.max(1, this.canvas.height);
    const proj = mat4Perspective((38 * Math.PI) / 180, aspect, 1, 2000);
    const view = mat4LookAt(eye, this.target, [0, 1, 0]);
    return { eye, vp: mat4Mul(proj, view) };
  }

  _visibleInstances() {
    return this.instances.filter((inst) => {
      if (inst.harness_id && this.hiddenHarnesses.has(inst.harness_id)) return false;
      if (inst.part_id && this.hiddenParts.has(inst.part_id)) return false;
      if (this.maxStep !== null && inst.step > this.maxStep) return false;
      return true;
    });
  }

  _instanceOffset(inst) {
    // In assembly step mode, slightly animate active step parts if explode > 0
    const e = this.explode;
    return [
      inst.baseOffset[0] + inst.explodeVec[0] * e,
      inst.baseOffset[1] + inst.explodeVec[1] * e,
      inst.baseOffset[2] + inst.explodeVec[2] * e,
    ];
  }

  render() {
    const gl = this.gl;
    if (!gl || this.canvas.width === 0 || this.canvas.height === 0) return;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);

    const { eye, vp } = this._getEyeAndVP();
    const list = this._visibleInstances();

    gl.useProgram(this.progMain);
    const uVP = gl.getUniformLocation(this.progMain, "uVP");
    const uOffset = gl.getUniformLocation(this.progMain, "uOffset");
    const uColor = gl.getUniformLocation(this.progMain, "uColor");
    const uAlpha = gl.getUniformLocation(this.progMain, "uAlpha");
    const uEye = gl.getUniformLocation(this.progMain, "uEye");
    const uHighlight = gl.getUniformLocation(this.progMain, "uHighlight");

    gl.uniformMatrix4fv(uVP, false, vp);
    gl.uniform3fv(uEye, eye);
    gl.uniform1i(gl.getUniformLocation(this.progMain, "uInk"), this.ink ? 1 : 0);

    const opaque = [];
    const trans = [];
    for (const inst of list) {
      const alpha = this.opacityFor?.(inst) ?? (this.xray && inst.isShell ? 0.28 : inst.opacity);
      if (alpha === 0) continue;
      if (alpha < 0.99) trans.push({ inst, alpha });
      else opaque.push({ inst, alpha: 1.0 });
    }

    // Pass 1: Opaque
    gl.disable(gl.BLEND);
    gl.depthMask(true);
    for (const { inst, alpha } of opaque) {
      const m = this.meshes.get(inst.mesh_key ?? inst.part_id);
      if (!m) continue;
      const hi =
        (inst.part_id && inst.part_id === this.selectedPartId) ||
        (inst.harness_id && inst.harness_id === this.selectedHarnessId) ||
        (this.activeStep !== null && inst.step === this.activeStep);
      gl.uniform3fv(uOffset, this._instanceOffset(inst));
      gl.uniform3fv(uColor, inst.color);
      gl.uniform1f(uAlpha, alpha);
      gl.uniform1f(uHighlight, hi ? 1.0 : 0.0);
      gl.bindVertexArray(m.vao);
      gl.drawArrays(gl.TRIANGLES, 0, m.vertexCount);
    }

    // Pass 2: Translucent (glass, diffuser, X-Ray shell)
    if (trans.length > 0) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      for (const { inst, alpha } of trans) {
        const m = this.meshes.get(inst.mesh_key ?? inst.part_id);
        if (!m) continue;
        const hi =
          (inst.part_id && inst.part_id === this.selectedPartId) ||
          (inst.harness_id && inst.harness_id === this.selectedHarnessId) ||
          (this.activeStep !== null && inst.step === this.activeStep);
        gl.uniform3fv(uOffset, this._instanceOffset(inst));
        gl.uniform3fv(uColor, inst.color);
        gl.uniform1f(uAlpha, alpha);
        gl.uniform1f(uHighlight, hi ? 1.0 : 0.0);
        gl.bindVertexArray(m.vao);
        gl.drawArrays(gl.TRIANGLES, 0, m.vertexCount);
      }
      gl.depthMask(true);
      gl.disable(gl.BLEND);
    }

    // Pass 3: Collision / Contact overlay boxes & Focused CAD Feature callout box
    const overlayBoxes = [];
    if (this.showCollisions && this.collisionBoxes.length > 0) overlayBoxes.push(...this.collisionBoxes);
    if (this.focusBox) overlayBoxes.push(this.focusBox);
    if (overlayBoxes.length > 0) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      for (const cb of overlayBoxes) {
        const m = this.meshes.get(cb.mesh_key);
        if (!m) continue;
        gl.uniform3fv(uOffset, [0, 0, 0]);
        gl.uniform3fv(uColor, cb.color);
        gl.uniform1f(uAlpha, cb.alpha);
        gl.uniform1f(uHighlight, 0.0);
        gl.bindVertexArray(m.vao);
        gl.drawArrays(gl.TRIANGLES, 0, m.vertexCount);
      }
      gl.depthMask(true);
      gl.disable(gl.BLEND);
    }
    gl.bindVertexArray(null);
    this.onRender?.(vp);
  }

  pickAt(clientX, clientY) {
    const gl = this.gl;
    const rect = this.canvas.getBoundingClientRect();
    const dpr = this.canvas.width / Math.max(1, rect.width);
    const px = Math.floor((clientX - rect.left) * dpr);
    const py = Math.floor((rect.height - (clientY - rect.top)) * dpr);
    if (px < 0 || py < 0 || px >= this.canvas.width || py >= this.canvas.height) return null;

    const { vp } = this._getEyeAndVP();
    const list = this._visibleInstances().filter((i) => !(this.xray && i.isShell) && (this.opacityFor?.(i) ?? 1) >= 0.1);

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.pickFbo);
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);

    gl.useProgram(this.progPick);
    const uVP = gl.getUniformLocation(this.progPick, "uVP");
    const uOffset = gl.getUniformLocation(this.progPick, "uOffset");
    const uPickColor = gl.getUniformLocation(this.progPick, "uPickColor");
    gl.uniformMatrix4fv(uVP, false, vp);

    for (let i = 0; i < list.length; i++) {
      const inst = list[i];
      const m = this.meshes.get(inst.mesh_key ?? inst.part_id);
      if (!m) continue;
      const id = i + 1;
      gl.uniform3fv(uOffset, this._instanceOffset(inst));
      gl.uniform3f(uPickColor, (id & 255) / 255, ((id >> 8) & 255) / 255, ((id >> 16) & 255) / 255);
      gl.bindVertexArray(m.pickVao);
      gl.drawArrays(gl.TRIANGLES, 0, m.vertexCount);
    }

    const pixel = new Uint8Array(4);
    gl.readPixels(px, py, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.bindVertexArray(null);

    const id = pixel[0] + (pixel[1] << 8) + (pixel[2] << 16);
    if (id > 0 && id <= list.length) {
      return list[id - 1];
    }
    return null;
  }

  _bindEvents() {
    let dragging = false;
    let mode = "orbit";
    let sx = 0, sy = 0, moved = 0;

    this.canvas.addEventListener("contextmenu", (e) => e.preventDefault());
    this.canvas.addEventListener("pointerdown", (e) => {
      dragging = true;
      mode = e.button === 2 || e.shiftKey ? "pan" : "orbit";
      sx = e.clientX; sy = e.clientY; moved = 0;
      this.canvas.setPointerCapture(e.pointerId);
    });
    this.canvas.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const dx = e.clientX - sx, dy = e.clientY - sy;
      sx = e.clientX; sy = e.clientY;
      moved += Math.hypot(dx, dy);
      if (mode === "orbit") {
        this.yaw -= dx * 0.008;
        this.pitch = Math.max(-1.48, Math.min(1.48, this.pitch + dy * 0.008));
      } else {
        const scale = this.dist * 0.0014;
        const right = [Math.cos(this.yaw), 0, -Math.sin(this.yaw)];
        this.target[0] -= right[0] * dx * scale;
        this.target[2] -= right[2] * dx * scale;
        this.target[1] += dy * scale;
      }
      this.render();
    });
    this.canvas.addEventListener("pointerup", (e) => {
      if (!dragging) return;
      dragging = false;
      if (moved < 5) {
        const hit = this.pickAt(e.clientX, e.clientY);
        if (this.onPick) this.onPick(hit);
      }
    });
    this.canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.dist = Math.max(70, Math.min(600, this.dist * (1 + e.deltaY * 0.001)));
      this.render();
    }, { passive: false });
  }
}
