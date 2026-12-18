import type { Assembly, Connector, Harness } from "./schema.ts";
import type { LoadedWorkspace } from "./loader.ts";
import type { ValidationIssue } from "./validator.ts";

export interface PinMapRow {
  from_pin: number;
  from_net: string;
  to_pin: number;
  to_net: string;
  ok: boolean;
  reason?: string;
}

export interface EvaluatedHarness {
  id: string;
  name: string;
  part_id?: string;
  kind: "wire" | "ribbon" | "coax";
  from: { instance_id: string; part_id: string; connector_id: string; family: string };
  to: { instance_id: string; part_id: string; connector_id: string; family: string };
  wiring: "1-to-1" | "reversed" | number[];
  length_mm: number;
  path_length_mm: number;
  slack_mm: number;
  min_bend_radius_mm: number;
  actual_min_bend_radius_mm: number;
  diameter_mm: number;
  ribbon_width_mm?: number;
  ribbon_thickness_mm?: number;
  color: string;
  optional: boolean;
  ok: boolean;
  pin_map: PinMapRow[];
  issues: ValidationIssue[];
  /** Sampled 3D polyline in FreeCAD mm frame for WebGL rendering */
  points: [number, number, number][];
}

type Vec3 = [number, number, number];

function add(a: Vec3, b: Vec3): Vec3 { return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]; }
function sub(a: Vec3, b: Vec3): Vec3 { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
function scale(a: Vec3, s: number): Vec3 { return [a[0] * s, a[1] * s, a[2] * s]; }
function len(a: Vec3): number { return Math.hypot(a[0], a[1], a[2]); }
function norm(a: Vec3): Vec3 {
  const l = len(a) || 1;
  return [a[0] / l, a[1] / l, a[2] / l];
}
function cross(a: Vec3, b: Vec3): Vec3 {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}
function dot(a: Vec3, b: Vec3): number {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}
function rotateEulerXYZ(v: Vec3, rotDeg?: Vec3): Vec3 {
  if (!rotDeg || (rotDeg[0] === 0 && rotDeg[1] === 0 && rotDeg[2] === 0)) return v;
  let [x, y, z] = v;
  const rx = (rotDeg[0] * Math.PI) / 180;
  const ry = (rotDeg[1] * Math.PI) / 180;
  const rz = (rotDeg[2] * Math.PI) / 180;
  if (rx !== 0) {
    const c = Math.cos(rx), s = Math.sin(rx);
    [y, z] = [y * c - z * s, y * s + z * c];
  }
  if (ry !== 0) {
    const c = Math.cos(ry), s = Math.sin(ry);
    [x, z] = [x * c + z * s, -x * s + z * c];
  }
  if (rz !== 0) {
    const c = Math.cos(rz), s = Math.sin(rz);
    [x, y] = [x * c - y * s, x * s + y * c];
  }
  return [x, y, z];
}

function isPowerNet(net: string): boolean {
  const u = net.toUpperCase();
  return u === "GND" || u.startsWith("+") || u.includes("5V") || u.includes("3.3V") || u.includes("VDD") || u.includes("VCC") || u.includes("VBAT") || u.includes("SCAP");
}

function netsCompatible(a: string, b: string): { ok: boolean; isShort: boolean; reason?: string } {
  const na = a.trim().toUpperCase();
  const nb = b.trim().toUpperCase();
  if (na === nb) return { ok: true, isShort: false };
  if (na === "NC" || nb === "NC") return { ok: true, isShort: false };
  // Allow RF_ANT <-> RF_ANT etc. already handled by equality; otherwise mismatch
  const powerMismatch = isPowerNet(na) || isPowerNet(nb);
  return {
    ok: false,
    isShort: powerMismatch,
    reason: powerMismatch
      ? `POWER/GND SHORT: "${a}" connected to "${b}"`
      : `Signal mismatch: "${a}" connected to "${b}"`,
  };
}

/** Evaluate a cubic Hermite segment between p0 and p1 with endpoint tangents m0 and m1 */
function sampleHermiteSegment(p0: Vec3, m0: Vec3, p1: Vec3, m1: Vec3, segSamples: number): Vec3[] {
  const out: Vec3[] = [];
  for (let s = 0; s < segSamples; s++) {
    const u = s / segSamples;
    const u2 = u * u;
    const u3 = u2 * u;
    const h00 = 2 * u3 - 3 * u2 + 1;
    const h10 = u3 - 2 * u2 + u;
    const h01 = -2 * u3 + 3 * u2;
    const h11 = u3 - u2;
    out.push([
      h00 * p0[0] + h10 * m0[0] + h01 * p1[0] + h11 * m1[0],
      h00 * p0[1] + h10 * m0[1] + h01 * p1[1] + h11 * m1[1],
      h00 * p0[2] + h10 * m0[2] + h01 * p1[2] + h11 * m1[2],
    ]);
  }
  return out;
}

/**
 * Sample a physically accurate 3D harness path:
 *  1. Rigid straight stub from pStart along +fromDir for startKeepout mm
 *  2. C1-continuous clamped Hermite / centripetal Catmull-Rom spline through
 *     [pStartOut, ...waypoints, pEndOut], with endpoint tangents strictly aligned
 *     with +fromDir at pStartOut and -toDir at pEndOut
 *  3. Rigid straight stub from pEndOut along -toDir into pEnd for endKeepout mm
 */
function sampleHarnessPath(
  pStart: Vec3,
  fromDir: Vec3,
  startKeepout: number,
  waypoints: Vec3[],
  pEnd: Vec3,
  toDir: Vec3,
  endKeepout: number,
  segSamples = 12
): { pts: Vec3[]; startStubPts: number; endStubPts: number } {
  const fDir = norm(fromDir);
  const tDir = norm(toDir);
  const pStartOut = startKeepout > 0.05 ? add(pStart, scale(fDir, startKeepout)) : pStart;
  const pEndOut = endKeepout > 0.05 ? add(pEnd, scale(tDir, endKeepout)) : pEnd;

  // Deduplicate near-identical consecutive knots in the free-cable span
  const rawKnots: Vec3[] = [pStartOut, ...waypoints, pEndOut];
  const knots: Vec3[] = [rawKnots[0]];
  for (let i = 1; i < rawKnots.length; i++) {
    if (len(sub(rawKnots[i], knots[knots.length - 1])) > 0.25) knots.push(rawKnots[i]);
  }
  // Ensure the final knot is pEndOut if it got dropped while other waypoints existed
  if (knots.length >= 2 && len(sub(pEndOut, knots[knots.length - 1])) > 0.01) {
    knots[knots.length - 1] = pEndOut;
  }

  const pts: Vec3[] = [];

  // 1. Straight rigid exit stub from connector mouth along +fromDir
  if (startKeepout > 0.05) {
    const stubSteps = Math.max(2, Math.round(startKeepout / 1.5));
    for (let s = 0; s < stubSteps; s++) {
      pts.push(add(pStart, scale(fDir, (startKeepout * s) / stubSteps)));
    }
  }

  // 2. Smooth C1 curve across knots with clamped start/end tangents
  if (knots.length >= 2) {
    const n = knots.length;
    const alpha = 0.5;
    const dt: number[] = [];
    for (let i = 0; i < n - 1; i++) {
      dt.push(Math.pow(Math.max(1e-4, len(sub(knots[i + 1], knots[i]))), alpha));
    }

    // Compute per-knot parameter-space derivative dP/dt for interior knots
    const deriv: Vec3[] = new Array(n);
    for (let i = 1; i < n - 1; i++) {
      const dtPrev = dt[i - 1];
      const dtNext = dt[i];
      const vPrev = scale(sub(knots[i], knots[i - 1]), 1 / dtPrev);
      const vNext = scale(sub(knots[i + 1], knots[i]), 1 / dtNext);
      // Centripetal Catmull-Rom derivative at knot i
      const wPrev = dtNext / (dtPrev + dtNext);
      const wNext = dtPrev / (dtPrev + dtNext);
      deriv[i] = add(scale(vPrev, wPrev), scale(vNext, wNext));
    }

    // Clamped endpoint tangents: strictly along +fDir at start and -tDir at end
    const startSegLen = len(sub(knots[1], knots[0]));
    const endSegLen = len(sub(knots[n - 1], knots[n - 2]));
    const clampScale = (segLen: number, dir: Vec3, chord: Vec3): number => {
      const align = dot(dir, norm(chord));
      // Natural unit-speed Hermite tangent magnitude (~1.05..1.35 * segLen) prevents artificial curvature spikes at connector exits
      const factor = align < 0 ? 1.35 : 1.05;
      return Math.max(2.0, Math.min(segLen * 1.45, segLen * factor));
    };
    const mStart = scale(fDir, clampScale(startSegLen, fDir, sub(knots[1], knots[0])));
    const mEnd = scale(tDir, -clampScale(endSegLen, scale(tDir, -1), sub(knots[n - 1], knots[n - 2])));

    for (let i = 0; i < n - 1; i++) {
      const m0 = i === 0 ? mStart : scale(deriv[i], dt[i]);
      const m1 = i === n - 2 ? mEnd : scale(deriv[i + 1], dt[i]);
      pts.push(...sampleHermiteSegment(knots[i], m0, knots[i + 1], m1, segSamples));
    }
    pts.push(knots[n - 1]);
  } else {
    pts.push(pStartOut);
  }

  // 3. Straight rigid entry stub into destination connector along -toDir
  if (endKeepout > 0.05) {
    const stubSteps = Math.max(2, Math.round(endKeepout / 1.5));
    for (let s = 1; s <= stubSteps; s++) {
      pts.push(add(pEndOut, scale(tDir, (-endKeepout * s) / stubSteps)));
    }
  }

  return {
    pts,
    startStubPts: startKeepout > 0.05 ? Math.max(2, Math.round(startKeepout / 1.5)) : 0,
    endStubPts: endKeepout > 0.05 ? Math.max(2, Math.round(endKeepout / 1.5)) : 0,
  };
}

/** Compute arc length and minimum Menger radius of curvature along free-cable spline interior */
function analyzeCurve(pts: Vec3[], skipStart = 0, skipEnd = 0): { pathLength: number; minRadius: number } {
  let pathLength = 0;
  for (let i = 1; i < pts.length; i++) {
    pathLength += len(sub(pts[i], pts[i - 1]));
  }

  let minRadius = Infinity;
  // Evaluate curvature over a 2-step stride inside the free-cable spline (skipping rigid connector stub junctions)
  const stride = 2;
  const iStart = Math.max(stride, skipStart + stride);
  const iEnd = Math.min(pts.length - stride, pts.length - skipEnd - stride);
  for (let i = iStart; i < iEnd; i++) {
    const pPrev = pts[i - stride];
    const pCurr = pts[i];
    const pNext = pts[i + stride];
    const a = len(sub(pCurr, pPrev));
    const b = len(sub(pNext, pCurr));
    const c = len(sub(pNext, pPrev));
    const area2 = len(cross(sub(pCurr, pPrev), sub(pNext, pPrev))); // 2 * triangle area
    if (area2 > 1e-4 && a > 0.05 && b > 0.05 && c > 0.05) {
      const R = (a * b * c) / (2 * area2);
      if (R < minRadius) minRadius = R;
    }
  }

  return {
    pathLength: Math.round(pathLength * 10) / 10,
    minRadius: Number.isFinite(minRadius) ? Math.round(minRadius * 10) / 10 : 999,
  };
}

export function evaluateHarnesses(ws: LoadedWorkspace, asm: Assembly): EvaluatedHarness[] {
  // Build instance_id -> { part_id, pos, rot } map
  const instMap = new Map<string, { part_id: string; pos: Vec3; rot?: Vec3 }>();
  for (const s of asm.steps) {
    for (const inst of s.instances) {
      instMap.set(inst.instance_id, {
        part_id: inst.part_id,
        pos: inst.transform?.position ?? [0, 0, 0],
        rot: inst.transform?.rotation,
      });
    }
  }

  const results: EvaluatedHarness[] = [];

  for (const h of asm.harnesses) {
    const issues: ValidationIssue[] = [];
    const scope = `assemblies/${asm.id}/harnesses/${h.id}`;

    const fromInst = instMap.get(h.from.instance_id);
    const toInst = instMap.get(h.to.instance_id);
    const fromPart = fromInst ? ws.parts.get(fromInst.part_id)?.part : undefined;
    const toPart = toInst ? ws.parts.get(toInst.part_id)?.part : undefined;
    const fromConn: Connector | undefined = fromPart?.connectors.find((c) => c.id === h.from.connector_id);
    const toConn: Connector | undefined = toPart?.connectors.find((c) => c.id === h.to.connector_id);

    if (!fromInst || !fromPart || !fromConn) {
      issues.push({
        severity: "error",
        code: "HARNESS_MISSING_ENDPOINT",
        scope,
        message: `Unknown "from" endpoint ${h.from.instance_id}.${h.from.connector_id}`,
      });
    }
    if (!toInst || !toPart || !toConn) {
      issues.push({
        severity: "error",
        code: "HARNESS_MISSING_ENDPOINT",
        scope,
        message: `Unknown "to" endpoint ${h.to.instance_id}.${h.to.connector_id}`,
      });
    }
    if (h.part_id && !ws.parts.has(h.part_id)) {
      issues.push({
        severity: "error",
        code: "HARNESS_MISSING_PART",
        scope,
        message: `Harness references unknown part_id "${h.part_id}"`,
      });
    }

    if (!fromInst || !toInst || !fromConn || !toConn) {
      results.push({
        id: h.id,
        name: h.name,
        part_id: h.part_id,
        kind: h.kind,
        from: { instance_id: h.from.instance_id, part_id: fromInst?.part_id ?? "?", connector_id: h.from.connector_id, family: "?" },
        to: { instance_id: h.to.instance_id, part_id: toInst?.part_id ?? "?", connector_id: h.to.connector_id, family: "?" },
        wiring: h.wiring,
        length_mm: h.length_mm,
        path_length_mm: 0,
        slack_mm: 0,
        min_bend_radius_mm: h.min_bend_radius_mm,
        actual_min_bend_radius_mm: 0,
        diameter_mm: h.diameter_mm ?? 1.2,
        ribbon_width_mm: h.ribbon_width_mm,
        ribbon_thickness_mm: h.ribbon_thickness_mm,
        color: h.color ?? "#3a3f4b",
        optional: h.optional,
        ok: false,
        pin_map: [],
        issues,
        points: [],
      });
      continue;
    }

    // 1. Connector family & pin count check
    if (fromConn.family !== toConn.family) {
      issues.push({
        severity: "error",
        code: "CONNECTOR_FAMILY_MISMATCH",
        scope,
        message: `Connector family mismatch: ${fromConn.id} (${fromConn.family}) vs ${toConn.id} (${toConn.family})`,
      });
    }
    if (fromConn.pins.length !== toConn.pins.length) {
      issues.push({
        severity: "error",
        code: "PIN_COUNT_MISMATCH",
        scope,
        message: `Pin count mismatch: ${fromConn.id} has ${fromConn.pins.length} pins, ${toConn.id} has ${toConn.pins.length} pins`,
      });
    }

    // 2. Pin-by-pin electrical net compatibility
    const pinMap: PinMapRow[] = [];
    const n = Math.min(fromConn.pins.length, toConn.pins.length);
    for (let i = 0; i < n; i++) {
      let targetIdx: number;
      if (h.wiring === "1-to-1") targetIdx = i;
      else if (h.wiring === "reversed") targetIdx = n - 1 - i;
      else targetIdx = (h.wiring[i] ?? i + 1) - 1;

      const fromNet = fromConn.pins[i];
      const toNet = toConn.pins[targetIdx] ?? "UNCONNECTED";
      const cmp = netsCompatible(fromNet, toNet);
      pinMap.push({
        from_pin: i + 1,
        from_net: fromNet,
        to_pin: targetIdx + 1,
        to_net: toNet,
        ok: cmp.ok,
        reason: cmp.reason,
      });

      if (!cmp.ok) {
        issues.push({
          severity: "error",
          code: cmp.isShort ? "POWER_SHORT" : "PIN_MISMATCH",
          scope,
          message: `Pin ${i + 1} (${fromConn.id}:${fromNet}) -> Pin ${targetIdx + 1} (${toConn.id}:${toNet}): ${cmp.reason}`,
        });
      }
    }

    // 3. 3D Spline Path, Length & Bend-Radius Check
    const pStart = add(fromInst.pos, rotateEulerXYZ(fromConn.pos, fromInst.rot));
    const pEnd = add(toInst.pos, rotateEulerXYZ(toConn.pos, toInst.rot));
    const fromExitDir = norm(rotateEulerXYZ(fromConn.exit_dir, fromInst.rot));
    const toExitDir = norm(rotateEulerXYZ(toConn.exit_dir, toInst.rot));

    const { pts: sampled, startStubPts, endStubPts } = sampleHarnessPath(
      pStart,
      fromExitDir,
      fromConn.plug_keepout_mm,
      h.waypoints,
      pEnd,
      toExitDir,
      toConn.plug_keepout_mm,
      12
    );
    const { pathLength, minRadius } = analyzeCurve(sampled, startStubPts, endStubPts);
    const slack = Math.round((h.length_mm - pathLength) * 10) / 10;

    if (h.length_mm < pathLength * 1.05) {
      issues.push({
        severity: "error",
        code: "CABLE_TOO_SHORT",
        scope,
        message: `Cable length ${h.length_mm} mm is shorter than required 3D path ${pathLength} mm (+5% margin)`,
      });
    } else if (h.kind !== "ribbon" && h.length_mm > pathLength * 3.0) {
      issues.push({
        severity: "info",
        code: "EXCESS_SLACK",
        scope,
        message: `Cable length ${h.length_mm} mm has ${slack} mm slack over ${pathLength} mm path (verify tuck space)`,
      });
    }

    if (minRadius < h.min_bend_radius_mm) {
      issues.push({
        severity: "warning",
        code: "BEND_RADIUS_VIOLATION",
        scope,
        message: `Tightest bend radius ${minRadius} mm is below minimum ${h.min_bend_radius_mm} mm`,
      });
    }

    const hasError = issues.some((i) => i.severity === "error");
    results.push({
      id: h.id,
      name: h.name,
      part_id: h.part_id,
      kind: h.kind,
      from: { instance_id: h.from.instance_id, part_id: fromInst.part_id, connector_id: fromConn.id, family: fromConn.family },
      to: { instance_id: h.to.instance_id, part_id: toInst.part_id, connector_id: toConn.id, family: toConn.family },
      wiring: h.wiring,
      length_mm: h.length_mm,
      path_length_mm: pathLength,
      slack_mm: slack,
      min_bend_radius_mm: h.min_bend_radius_mm,
      actual_min_bend_radius_mm: minRadius,
      diameter_mm: h.diameter_mm ?? (h.kind === "coax" ? 1.1 : 1.8),
      ribbon_width_mm: h.ribbon_width_mm,
      ribbon_thickness_mm: h.ribbon_thickness_mm,
      color: h.color ?? (h.kind === "ribbon" ? "#d97a2b" : h.kind === "coax" ? "#262a33" : "#4a5568"),
      optional: h.optional,
      ok: !hasError,
      pin_map: pinMap,
      issues,
      points: sampled.map((p) => [Math.round(p[0] * 100) / 100, Math.round(p[1] * 100) / 100, Math.round(p[2] * 100) / 100]),
    });
  }

  return results;
}
