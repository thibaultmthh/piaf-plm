import { evaluateHarnesses } from "./harness.ts";
import { checkClearances, type ClearanceHit } from "./clearance.ts";
import fs from "node:fs";
import type { Assembly } from "./schema.ts";
import type { LoadedWorkspace } from "./loader.ts";

export interface CollisionPair {
  a_instance: string;
  a_part: string;
  b_instance: string;
  b_part: string;
  status: "collision" | "intentional_contact";
  overlap_tris: number;
  overlap_bbox: {
    min: [number, number, number];
    max: [number, number, number];
    center: [number, number, number];
    size: [number, number, number];
  };
  note?: string;
}

export interface FloatingAdhesive {
  instance_id: string;
  label: string;
  target_part: string;
  max_gap_mm: number;
  min_gap_mm: number;
  note: string;
}

export interface BlockedConnector {
  part_id: string;
  connector_id: string;
  family: string;
  blocker_part: string;
  hit_dist_mm: number;
  keepout_mm: number;
  hit_point: [number, number, number];
  note: string;
}

export interface CollisionReport {
  tolerance_mm: number;
  checked_instances: number;
  checked_pairs: number;
  hard_collisions: number;
  intentional_contacts: number;
  floating_adhesives: FloatingAdhesive[];
  clearance_hits: ClearanceHit[];
  blocked_connectors: BlockedConnector[];
  pairs: CollisionPair[];
}

interface TriMesh {
  instance_id: string;
  part_id: string;
  /** Flat array [ax,ay,az, bx,by,bz, cx,cy,cz, ...] in FreeCAD world mm */
  tris: Float32Array;
  triCount: number;
  bbox: [number, number, number, number, number, number]; // minX,minY,minZ,maxX,maxY,maxZ
}

function loadStlTriangles(absPath: string, offset: [number, number, number]): Float32Array {
  const buf = fs.readFileSync(absPath);
  const isBinary = buf.length >= 84 && 84 + buf.readUInt32LE(80) * 50 === buf.length;
  const [ox, oy, oz] = offset;
  if (isBinary) {
    const n = buf.readUInt32LE(80);
    const out = new Float32Array(n * 9);
    let off = 84;
    for (let i = 0; i < n; i++) {
      off += 12;
      const base = i * 9;
      for (let v = 0; v < 3; v++) {
        out[base + v * 3] = buf.readFloatLE(off) + ox;
        out[base + v * 3 + 1] = buf.readFloatLE(off + 4) + oy;
        out[base + v * 3 + 2] = buf.readFloatLE(off + 8) + oz;
        off += 12;
      }
      off += 2;
    }
    return out;
  }
  const verts: number[] = [];
  for (const raw of buf.toString("utf8").split(/\r?\n/)) {
    const l = raw.trim();
    if (l.startsWith("vertex ")) {
      const p = l.split(/\s+/);
      verts.push(Number(p[1]) + ox, Number(p[2]) + oy, Number(p[3]) + oz);
    }
  }
  return new Float32Array(verts);
}

function computeBbox(tris: Float32Array): [number, number, number, number, number, number] {
  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  for (let i = 0; i < tris.length; i += 3) {
    const x = tris[i], y = tris[i + 1], z = tris[i + 2];
    if (x < minX) minX = x; if (y < minY) minY = y; if (z < minZ) minZ = z;
    if (x > maxX) maxX = x; if (y > maxY) maxY = y; if (z > maxZ) maxZ = z;
  }
  return [minX, minY, minZ, maxX, maxY, maxZ];
}

function aabbOverlap(a: number[], b: number[], tol: number): boolean {
  return (
    a[0] <= b[3] - tol && a[3] >= b[0] + tol &&
    a[1] <= b[4] - tol && a[4] >= b[1] + tol &&
    a[2] <= b[5] - tol && a[5] >= b[2] + tol
  );
}

/** Fast Möller–Trumbore ray-segment vs triangle check for triangle-triangle intersection */
function segHitsTri(
  p0x: number, p0y: number, p0z: number,
  p1x: number, p1y: number, p1z: number,
  v0x: number, v0y: number, v0z: number,
  v1x: number, v1y: number, v1z: number,
  v2x: number, v2y: number, v2z: number,
  eps: number
): boolean {
  const dx = p1x - p0x, dy = p1y - p0y, dz = p1z - p0z;
  const e1x = v1x - v0x, e1y = v1y - v0y, e1z = v1z - v0z;
  const e2x = v2x - v0x, e2y = v2y - v0y, e2z = v2z - v0z;
  const hx = dy * e2z - dz * e2y;
  const hy = dz * e2x - dx * e2z;
  const hz = dx * e2y - dy * e2x;
  const a = e1x * hx + e1y * hy + e1z * hz;
  if (Math.abs(a) < 1e-7) return false;
  const f = 1 / a;
  const sx = p0x - v0x, sy = p0y - v0y, sz = p0z - v0z;
  const u = f * (sx * hx + sy * hy + sz * hz);
  if (u < eps || u > 1 - eps) return false;
  const qx = sy * e1z - sz * e1y;
  const qy = sz * e1x - sx * e1z;
  const qz = sx * e1y - sy * e1x;
  const v = f * (dx * qx + dy * qy + dz * qz);
  if (v < eps || u + v > 1 - eps) return false;
  const t = f * (e2x * qx + e2y * qy + e2z * qz);
  return t > eps && t < 1 - eps;
}

function triIntersectsTri(A: Float32Array, ia: number, B: Float32Array, ib: number): boolean {
  const ax0 = A[ia], ay0 = A[ia+1], az0 = A[ia+2];
  const ax1 = A[ia+3], ay1 = A[ia+4], az1 = A[ia+5];
  const ax2 = A[ia+6], ay2 = A[ia+7], az2 = A[ia+8];
  const bx0 = B[ib], by0 = B[ib+1], bz0 = B[ib+2];
  const bx1 = B[ib+3], by1 = B[ib+4], bz1 = B[ib+5];
  const bx2 = B[ib+6], by2 = B[ib+7], bz2 = B[ib+8];

  // Quick tri-AABB reject
  const aMinX = Math.min(ax0, ax1, ax2), aMaxX = Math.max(ax0, ax1, ax2);
  const bMinX = Math.min(bx0, bx1, bx2), bMaxX = Math.max(bx0, bx1, bx2);
  if (aMaxX < bMinX || bMaxX < aMinX) return false;
  const aMinY = Math.min(ay0, ay1, ay2), aMaxY = Math.max(ay0, ay1, ay2);
  const bMinY = Math.min(by0, by1, by2), bMaxY = Math.max(by0, by1, by2);
  if (aMaxY < bMinY || bMaxY < aMinY) return false;
  const aMinZ = Math.min(az0, az1, az2), aMaxZ = Math.max(az0, az1, az2);
  const bMinZ = Math.min(bz0, bz1, bz2), bMaxZ = Math.max(bz0, bz1, bz2);
  if (aMaxZ < bMinZ || bMaxZ < aMinZ) return false;

  const eps = 0.02;
  return (
    segHitsTri(ax0,ay0,az0, ax1,ay1,az1, bx0,by0,bz0, bx1,by1,bz1, bx2,by2,bz2, eps) ||
    segHitsTri(ax1,ay1,az1, ax2,ay2,az2, bx0,by0,bz0, bx1,by1,bz1, bx2,by2,bz2, eps) ||
    segHitsTri(ax2,ay2,az2, ax0,ay0,az0, bx0,by0,bz0, bx1,by1,bz1, bx2,by2,bz2, eps) ||
    segHitsTri(bx0,by0,bz0, bx1,by1,bz1, ax0,ay0,az0, ax1,ay1,az1, ax2,ay2,az2, eps) ||
    segHitsTri(bx1,by1,bz1, bx2,by2,bz2, ax0,ay0,az0, ax1,ay1,az1, ax2,ay2,az2, eps) ||
    segHitsTri(bx2,by2,bz2, bx0,by0,bz0, ax0,ay0,az0, ax1,ay1,az1, ax2,ay2,az2, eps)
  );
}

function basePartFamily(id: string): string {
  return id.replace(/_v\d+$/, "");
}

function pairKey(a: string, b: string): string {
  const fa = basePartFamily(a);
  const fb = basePartFamily(b);
  return fa < fb ? `${fa}|${fb}` : `${fb}|${fa}`;
}

// Known intentional mechanical mates / press-fits / compressed gaskets
const INTENTIONAL_MATES = new Set(
  [
    ["enclosure_body_cnc", "backplate_pcabs"],
    ["enclosure_body_cnc", "diffuser_pmma"],
    ["enclosure_body_cnc", "button_cap_cnc"],
    ["enclosure_body_cnc", "button_cap_silver_cnc"],
    ["enclosure_body_cnc", "button_cap_orange_cnc"],
    ["enclosure_body_cnc", "midframe_pcabs"],
    ["enclosure_body_print", "backplate_pcabs"],
    ["enclosure_body_print", "diffuser_pmma"],
    ["enclosure_body_print", "button_cap_cnc"],
    ["enclosure_body_print", "button_cap_silver_cnc"],
    ["enclosure_body_print", "button_cap_orange_cnc"],
    ["enclosure_body_print", "midframe_pcabs"],
    ["backplate_pcabs", "sen66_gasket_silicone"],
    ["sen66_sensor", "sen66_gasket_silicone"],
    ["sen66_sensor", "midframe_pcabs"],
    ["supercap_5v5_2f5", "midframe_pcabs"],
    ["pcba_usbc", "midframe_pcabs"],
    ["pcba_buttons", "midframe_pcabs"],
    ["pcba_buttons", "button_cap_cnc"],
    ["pcba_buttons", "button_cap_silver_cnc"],
    ["pcba_buttons", "button_cap_orange_cnc"],
  ].map(([a, b]) => pairKey(a, b))
);

export function runCollisionCheck(ws: LoadedWorkspace, asm: Assembly, toleranceMm = 0.15): CollisionReport {
  const meshes: TriMesh[] = [];

  for (const step of asm.steps) {
    for (const inst of step.instances) {
      const lp = ws.parts.get(inst.part_id);
      if (!lp || !lp.stl_meta) continue;
      if (lp.part.kind === "consumable") continue;
      const pos = inst.transform?.position ?? [0, 0, 0];
      const tris = loadStlTriangles(lp.stl_meta.file, pos);
      if (tris.length < 9) continue;
      meshes.push({
        instance_id: inst.instance_id,
        part_id: inst.part_id,
        tris,
        triCount: tris.length / 9,
        bbox: computeBbox(tris),
      });
    }
  }

  const pairs: CollisionPair[] = [];
  let checkedPairs = 0;
  const CELL = 5.0; // 5 mm spatial hash cell

  for (let i = 0; i < meshes.length; i++) {
    for (let j = i + 1; j < meshes.length; j++) {
      const A = meshes[i];
      const B = meshes[j];
      if (A.part_id === B.part_id) continue;
      checkedPairs++;
      if (!aabbOverlap(A.bbox, B.bbox, toleranceMm)) continue;

      // Intersection region AABB
      const ix0 = Math.max(A.bbox[0], B.bbox[0]) - 0.5;
      const iy0 = Math.max(A.bbox[1], B.bbox[1]) - 0.5;
      const iz0 = Math.max(A.bbox[2], B.bbox[2]) - 0.5;
      const ix1 = Math.min(A.bbox[3], B.bbox[3]) + 0.5;
      const iy1 = Math.min(A.bbox[4], B.bbox[4]) + 0.5;
      const iz1 = Math.min(A.bbox[5], B.bbox[5]) + 0.5;

      // Index A's triangles inside the overlap region into spatial hash
      const grid = new Map<string, number[]>();
      for (let ta = 0; ta < A.triCount; ta++) {
        const k = ta * 9;
        const minX = Math.min(A.tris[k], A.tris[k+3], A.tris[k+6]);
        const maxX = Math.max(A.tris[k], A.tris[k+3], A.tris[k+6]);
        if (maxX < ix0 || minX > ix1) continue;
        const minY = Math.min(A.tris[k+1], A.tris[k+4], A.tris[k+7]);
        const maxY = Math.max(A.tris[k+1], A.tris[k+4], A.tris[k+7]);
        if (maxY < iy0 || minY > iy1) continue;
        const minZ = Math.min(A.tris[k+2], A.tris[k+5], A.tris[k+8]);
        const maxZ = Math.max(A.tris[k+2], A.tris[k+5], A.tris[k+8]);
        if (maxZ < iz0 || minZ > iz1) continue;

        const cx0 = Math.floor(minX / CELL), cx1 = Math.floor(maxX / CELL);
        const cy0 = Math.floor(minY / CELL), cy1 = Math.floor(maxY / CELL);
        const cz0 = Math.floor(minZ / CELL), cz1 = Math.floor(maxZ / CELL);
        for (let cx = cx0; cx <= cx1; cx++) {
          for (let cy = cy0; cy <= cy1; cy++) {
            for (let cz = cz0; cz <= cz1; cz++) {
              const key = `${cx},${cy},${cz}`;
              let bucket = grid.get(key);
              if (!bucket) { bucket = []; grid.set(key, bucket); }
              bucket.push(k);
            }
          }
        }
      }

      if (grid.size === 0) continue;

      let hits = 0;
      let oMinX = Infinity, oMinY = Infinity, oMinZ = Infinity;
      let oMaxX = -Infinity, oMaxY = -Infinity, oMaxZ = -Infinity;

      for (let tb = 0; tb < B.triCount; tb++) {
        const kb = tb * 9;
        const minX = Math.min(B.tris[kb], B.tris[kb+3], B.tris[kb+6]);
        const maxX = Math.max(B.tris[kb], B.tris[kb+3], B.tris[kb+6]);
        if (maxX < ix0 || minX > ix1) continue;
        const minY = Math.min(B.tris[kb+1], B.tris[kb+4], B.tris[kb+7]);
        const maxY = Math.max(B.tris[kb+1], B.tris[kb+4], B.tris[kb+7]);
        if (maxY < iy0 || minY > iy1) continue;
        const minZ = Math.min(B.tris[kb+2], B.tris[kb+5], B.tris[kb+8]);
        const maxZ = Math.max(B.tris[kb+2], B.tris[kb+5], B.tris[kb+8]);
        if (maxZ < iz0 || minZ > iz1) continue;

        const cx0 = Math.floor(minX / CELL), cx1 = Math.floor(maxX / CELL);
        const cy0 = Math.floor(minY / CELL), cy1 = Math.floor(maxY / CELL);
        const cz0 = Math.floor(minZ / CELL), cz1 = Math.floor(maxZ / CELL);

        let hitThisTri = false;
        for (let cx = cx0; cx <= cx1 && !hitThisTri; cx++) {
          for (let cy = cy0; cy <= cy1 && !hitThisTri; cy++) {
            for (let cz = cz0; cz <= cz1 && !hitThisTri; cz++) {
              const bucket = grid.get(`${cx},${cy},${cz}`);
              if (!bucket) continue;
              for (let bi = 0; bi < bucket.length; bi++) {
                if (triIntersectsTri(A.tris, bucket[bi], B.tris, kb)) {
                  hitThisTri = true;
                  hits++;
                  if (minX < oMinX) oMinX = minX; if (minY < oMinY) oMinY = minY; if (minZ < oMinZ) oMinZ = minZ;
                  if (maxX > oMaxX) oMaxX = maxX; if (maxY > oMaxY) oMaxY = maxY; if (maxZ > oMaxZ) oMaxZ = maxZ;
                  break;
                }
              }
            }
          }
        }
      }

      if (hits > 0) {
        const r2 = (n: number) => Math.round(n * 100) / 100;
        const sx = r2(oMaxX - oMinX), sy = r2(oMaxY - oMinY), sz = r2(oMaxZ - oMinZ);
        const minDim = Math.min(sx, sy, sz);
        // Ignore ultra-thin grazing touches below toleranceMm
        if (minDim < toleranceMm) continue;

        const pk = pairKey(A.part_id, B.part_id);
        const intentional = INTENTIONAL_MATES.has(pk) || INTENTIONAL_MATES.has(`${B.part_id}|${A.part_id}`);
        pairs.push({
          a_instance: A.instance_id,
          a_part: A.part_id,
          b_instance: B.instance_id,
          b_part: B.part_id,
          status: intentional ? "intentional_contact" : "collision",
          overlap_tris: hits,
          overlap_bbox: {
            min: [r2(oMinX), r2(oMinY), r2(oMinZ)],
            max: [r2(oMaxX), r2(oMaxY), r2(oMaxZ)],
            center: [r2((oMinX + oMaxX) / 2), r2((oMinY + oMaxY) / 2), r2((oMinZ + oMaxZ) / 2)],
            size: [sx, sy, sz],
          },
          note: intentional ? "Expected mechanical mate / gasket / cradle contact" : `Unexpected ${sx}x${sy}x${sz} mm interference (${hits} tris)`,
        });
      }
    }
  }

  // --- Automated Adhesive / Foam Surface-Flush Audit ---
  // Verifies every corner + center of every adhesive/foam pad sits flush (<= 0.35 mm) on its target STL mesh!
  function pointToTriDistSq(px: number, py: number, pz: number, tris: Float32Array, k: number): number {
    const ax = tris[k], ay = tris[k+1], az = tris[k+2];
    const bx = tris[k+3], by = tris[k+4], bz = tris[k+5];
    const cx = tris[k+6], cy = tris[k+7], cz = tris[k+8];
    const abx = bx - ax, aby = by - ay, abz = bz - az;
    const acx = cx - ax, acy = cy - ay, acz = cz - az;
    const apx = px - ax, apy = py - ay, apz = pz - az;
    const d1 = abx*apx + aby*apy + abz*apz, d2 = acx*apx + acy*apy + acz*apz;
    if (d1 <= 0 && d2 <= 0) return apx*apx + apy*apy + apz*apz;
    const bpx = px - bx, bpy = py - by, bpz = pz - bz;
    const d3 = abx*bpx + aby*bpy + abz*bpz, d4 = acx*bpx + acy*bpy + acz*bpz;
    if (d3 >= 0 && d4 <= d3) return bpx*bpx + bpy*bpy + bpz*bpz;
    const vc = d1*d4 - d3*d2;
    if (vc <= 0 && d1 >= 0 && d3 <= 0) {
      const v = d1 / (d1 - d3);
      const qx = ax + v*abx - px, qy = ay + v*aby - py, qz = az + v*abz - pz;
      return qx*qx + qy*qy + qz*qz;
    }
    const cpx = px - cx, cpy = py - cy, cpz = pz - cz;
    const d5 = abx*cpx + aby*cpy + abz*cpz, d6 = acx*cpx + acy*cpy + acz*cpz;
    if (d6 >= 0 && d5 <= d6) return cpx*cpx + cpy*cpy + cpz*cpz;
    const vb = d5*d2 - d1*d6;
    if (vb <= 0 && d2 >= 0 && d6 <= 0) {
      const w = d2 / (d2 - d6);
      const qx = ax + w*acx - px, qy = ay + w*acy - py, qz = az + w*acz - pz;
      return qx*qx + qy*qy + qz*qz;
    }
    const va = d3*d6 - d5*d4;
    if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) {
      const w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
      const qx = bx + w*(cx - bx) - px, qy = by + w*(cy - by) - py, qz = bz + w*(cz - bz) - pz;
      return qx*qx + qy*qy + qz*qz;
    }
    const denom = 1 / (va + vb + vc);
    const v = vb * denom, w = vc * denom;
    const qx = ax + abx*v + acx*w - px, qy = ay + aby*v + acy*w - py, qz = az + abz*v + acz*w - pz;
    return qx*qx + qy*qy + qz*qz;
  }

  function pointToMeshDist(px: number, py: number, pz: number, m: TriMesh): number {
    let best = Infinity;
    for (let t = 0; t < m.triCount; t++) {
      const k = t * 9;
      const d2 = pointToTriDistSq(px, py, pz, m.tris, k);
      if (d2 < best) best = d2;
    }
    return Math.sqrt(best);
  }

  const meshByPart = new Map<string, TriMesh>();
  for (const m of meshes) meshByPart.set(m.part_id, m);

  const floating_adhesives: FloatingAdhesive[] = [];
  const ADHESIVE_MAX_GAP_MM = 0.35;
  for (const step of asm.steps) {
    for (const inst of step.instances) {
      if (!inst.geometry?.length || !inst.bonding) continue;
      const targets = [inst.bonding.sticks_to, inst.bonding.bonds_to, inst.bonding.presses_against]
        .filter((t): t is string => Boolean(t) && meshByPart.has(t));
      for (const sh of inst.geometry) {
        if (sh.shape !== "box") continue;
        const [sx, sy, sz] = sh.size;
        const [cx, cy, cz] = sh.center;
        const [rx, ry, rz] = (sh.rotation ?? [0, 0, 0]).map((d) => (d * Math.PI) / 180);
        const cxR = Math.cos(rx), sxR = Math.sin(rx);
        const cyR = Math.cos(ry), syR = Math.sin(ry);
        const czR = Math.cos(rz), szR = Math.sin(rz);
        const toWorld = (lx: number, ly: number, lz: number): [number, number, number] => {
          let x = lx, y = ly * cxR - lz * sxR, z = ly * sxR + lz * cxR;
          let x1 = x * cyR + z * syR, z1 = -x * syR + z * cyR; x = x1; z = z1;
          let x2 = x * czR - y * szR, y2 = x * szR + y * czR;
          return [x2 + cx, y2 + cy, z + cz];
        };
        const uv: [number, number][] = [[0, 0], [-0.42, -0.42], [0.42, -0.42], [-0.42, 0.42], [0.42, 0.42]];
        for (const tPart of targets) {
          const mesh = meshByPart.get(tPart)!;
          // Evaluate both -Y and +Y faces of the adhesive box; pick whichever face mates with tPart
          let bestFaceMax = Infinity, bestFaceMin = Infinity;
          for (const faceSign of [-0.5, 0.5]) {
            let fMax = 0, fMin = Infinity;
            for (const [u, v] of uv) {
              const [wx, wy, wz] = toWorld(u * sx, faceSign * sy, v * sz);
              const d = pointToMeshDist(wx, wy, wz, mesh);
              if (d > fMax) fMax = d;
              if (d < fMin) fMin = d;
            }
            if (fMax < bestFaceMax) { bestFaceMax = fMax; bestFaceMin = fMin; }
          }
          if (bestFaceMax > ADHESIVE_MAX_GAP_MM) {
            const r2 = (n: number) => Math.round(n * 100) / 100;
            floating_adhesives.push({
              instance_id: inst.instance_id,
              label: sh.label ?? inst.label ?? inst.instance_id,
              target_part: tPart,
              max_gap_mm: r2(bestFaceMax),
              min_gap_mm: r2(bestFaceMin),
              note: `Adhesive face not planar/flush on ${tPart} (min=${r2(bestFaceMin)} mm, max=${r2(bestFaceMax)} mm > ${ADHESIVE_MAX_GAP_MM} mm)`,
            });
          }
        }
      }
    }
  }

  // --- Automated Connector Plug Keepout Audit ---
  // Projects every connector's mated plug keepout volume along exit_dir (applying instance transform)
  // and flags any solid mesh (e.g. midframe wall, lip, CNC boss) that blocks plug insertion or cable exit!
  const blocked_connectors: BlockedConnector[] = [];
  const r2c = (n: number) => Math.round(n * 100) / 100;
  for (const step of asm.steps) {
    for (const inst of step.instances) {
      const partId = inst.part_id;
      const lp = ws.parts.get(partId);
      if (!lp?.part.connectors?.length) continue;
      const [tx, ty, tz] = inst.transform?.position ?? [0, 0, 0];
      for (const conn of lp.part.connectors) {
        if (!conn.pos || !conn.exit_dir) continue;
        if (conn.family.startsWith("USB") || conn.family.startsWith("FPC")) continue;
        const keepout = Math.max(3.5, conn.plug_keepout_mm ?? 4.5);
        const len = Math.hypot(conn.exit_dir[0], conn.exit_dir[1], conn.exit_dir[2]);
        if (len < 1e-6) continue;
        const dx = conn.exit_dir[0] / len, dy = conn.exit_dir[1] / len, dz = conn.exit_dir[2] / len;
        const cx0 = conn.pos[0] + tx, cy0 = conn.pos[1] + ty, cz0 = conn.pos[2] + tz;

        for (const m of meshes) {
          if (m.part_id === partId) continue;
          if (m.part_id.includes("gasket") || m.part_id.includes("glass") || m.part_id.includes("eink")) continue;
          const p0x = cx0 + dx * 2.0, p0y = cy0 + dy * 2.0, p0z = cz0 + dz * 2.0;
          const p1x = cx0 + dx * (keepout + 1.0), p1y = cy0 + dy * (keepout + 1.0), p1z = cz0 + dz * (keepout + 1.0);
          const segBox: [number, number, number, number, number, number] = [
            Math.min(p0x, p1x) - 1.0, Math.min(p0y, p1y) - 1.0, Math.min(p0z, p1z) - 1.0,
            Math.max(p0x, p1x) + 1.0, Math.max(p0y, p1y) + 1.0, Math.max(p0z, p1z) + 1.0,
          ];
          if (!aabbOverlap(segBox, m.bbox, 0.0)) continue;

          let firstHitDist = Infinity;
          let hitPt: [number, number, number] = [0, 0, 0];
          const hitTol = conn.gender === "pad" ? 0.12 : 0.45;
          const stepMm = conn.gender === "pad" ? 0.35 : 0.5;
          for (let t = 2.0; t <= keepout + 1.0; t += stepMm) {
            const px = cx0 + dx * t;
            const py = cy0 + dy * t;
            const pz = cz0 + dz * t;
            const d = pointToMeshDist(px, py, pz, m);
            if (d <= hitTol) {
              firstHitDist = t;
              hitPt = [r2c(px), r2c(py), r2c(pz)];
              break;
            }
          }
          if (firstHitDist < Infinity) {
            blocked_connectors.push({
              part_id: partId,
              connector_id: conn.id,
              family: conn.family,
              blocker_part: m.part_id,
              hit_dist_mm: r2c(firstHitDist),
              keepout_mm: keepout,
              hit_point: hitPt,
              note: `Connector ${partId}.${conn.id} (${conn.family}) plug exit blocked by ${m.part_id} at ${r2c(firstHitDist)} mm (needs ${keepout} mm keepout)`,
            });
          }
        }
      }
    }
  }

  const audit = asm.clearance_audit;
  const clearance_hits = audit ? checkClearances(audit, meshes) : [];
  if (audit?.route_obstacle) {
    // Screen the same polyline as the 3D viewer, including spans between knots.
    // J6 uses its dedicated wide boxes rather than a round cable approximation.
    const obstacle = meshes.find(m => m.instance_id === audit.route_obstacle)!;
    const k = audit.tilt_slope, scale = Math.hypot(1,k);
    for (const h of evaluateHarnesses(ws, asm)) {
      if (h.kind === "ribbon") continue;
      const radius = h.diameter_mm / 2;
      let best = Infinity;
      let point: [number,number,number] = [0,0,0];
      for (let i=1; i<h.points.length; i++) {
        const a = h.points[i-1], b = h.points[i];
        const delta = b.map((v,j)=>v-a[j]);
        const count = Math.max(1, Math.ceil(Math.hypot(...delta)/0.25));
        for (let j=i===1 ? 0 : 1; j<=count; j++) {
          const [x,y,z] = a.map((v,n)=>v+delta[n]*j/count);
          const d = pointToMeshDist(x,y,z,obstacle);
          if (d < best) {
            best = d;
            point = [x,(y-k*z)/scale,(z+k*y)/scale];
          }
        }
      }
      if (best <= radius + audit.margin_mm) {
        clearance_hits.push({zone: h.id, instance: obstacle.instance_id, phase: "seated",
          margin_only: best > radius, point_local_mm: point.map(v=>Number(v.toFixed(3))) as typeof point});
      }
    }
  }

  return {
    clearance_hits,
    tolerance_mm: toleranceMm,
    checked_instances: meshes.length,
    checked_pairs: checkedPairs,
    hard_collisions: pairs.filter((p) => p.status === "collision").length,
    intentional_contacts: pairs.filter((p) => p.status === "intentional_contact").length,
    floating_adhesives,
    blocked_connectors,
    pairs,
  };
}

export function hasCollisionIssues(report: CollisionReport): boolean {
  return report.hard_collisions > 0 || report.floating_adhesives.length > 0 ||
    report.blocked_connectors.length > 0 || report.clearance_hits.length > 0;
}
