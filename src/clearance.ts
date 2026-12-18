import type { ClearanceAudit } from "./schema.ts";

type Point = [number, number, number];
type Plane = [number, number, number, number]; // n dot p >= offset
type Mesh = { instance_id: string; tris: Float32Array };
export interface ClearanceHit {
  zone: string;
  margin_only: boolean;
  instance: string;
  phase: "seated" | "insertion";
  point_local_mm: Point;
}

// Clip the entire facet, so even a broad flat rib with all vertices outside
// the protected region is detected. Inclusive planes retain grazing contacts.
function clip(poly: Point[], planes: Plane[]): Point[] {
  for (const [a,b,c,d] of planes) {
    if (!poly.length) break;
    const distance = ([x,y,z]: Point) => a*x + b*y + c*z - d + 1e-5;
    const output: Point[] = [];
    let prev = poly[poly.length - 1], u = distance(prev);
    for (const p of poly) {
      const v = distance(p);
      if ((u < 0) !== (v < 0)) {
        const t = u / (u - v);
        output.push(prev.map((q,i) => q + t*(p[i]-q)) as Point);
      }
      if (v >= 0) output.push(p);
      prev = p;
      u = v;
    }
    poly = output;
  }
  return poly;
}

export function checkClearances(audit: ClearanceAudit, meshes: Mesh[]): ClearanceHit[] {
  const hits: ClearanceHit[] = [];
  const k = audit.tilt_slope, cos = 1 / Math.hypot(1,k);
  for (const instance of audit.moving_instances) {
    const mesh = meshes.find(m => m.instance_id === instance);
    if (!mesh) throw new Error("Missing clearance mesh: " + instance);
    const points: Point[] = [];
    for (let i=0; i<mesh.tris.length; i+=3) {
      const x=mesh.tris[i], y=mesh.tris[i+1], z=mesh.tris[i+2];
      points.push([x, (y-k*z)*cos, (z+k*y)*cos]);
    }
    for (const zone of audit.zones) {
      const probe = (margin: number): ClearanceHit | undefined => {
        const [x,y,z] = zone.min.map(v=>v-margin), [X,Y,Z] = zone.max.map(v=>v+margin);
        const seated: Plane[] = [[1,0,0,x],[-1,0,0,-X],[0,1,0,y],[0,-1,0,-Y],[0,0,1,z],[0,0,-1,-Z]];
        // Moving parts start behind their seat (+world Y). Sweep the fixed
        // box oppositely in local Y,Z. z-k*y is invariant along this stroke.
        const dy = audit.stroke_mm*cos;
        const sweep: Plane[] = [[1,0,0,x],[-1,0,0,-X],[0,1,0,y-dy],[0,-1,0,-Y],
          [0,0,1,z-k*dy],[0,0,-1,-Z],[0,-k,1,z-k*Y],[0,k,-1,k*y-Z]];
        let hit: ClearanceHit | undefined;
        for (let i=0; i<points.length; i+=3) {
          const tri = points.slice(i,i+3);
          if (tri.every(p=>p[0]<x-1e-5) || tri.every(p=>p[0]>X+1e-5) ||
              tri.every(p=>p[1]>Y+1e-5) || tri.every(p=>p[2]>Z+1e-5)) continue;
          const contact = clip(tri,seated);
          if (!contact.length && hit) continue;
          const poly = contact.length ? contact : clip(tri,sweep);
          if (!poly.length) continue;
          const p = poly[0];
          const shift = Math.max(0,y-p[1],k>0 ? (z-p[2])/k : 0);
          const point = [p[0],p[1]+shift,p[2]+k*shift].map(v=>Number(v.toFixed(3))) as Point;
          hit = {margin_only: margin > 0, zone: zone.id, instance, phase: contact.length ? "seated" : "insertion", point_local_mm: point};
          if (contact.length) break;
        }
        return hit;
      };
      const hit = probe(0) ?? (audit.margin_mm ? probe(audit.margin_mm) : undefined);
      if (hit) hits.push(hit);
    }
  }
  return hits;
}
