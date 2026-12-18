import fs from "node:fs";
import crypto from "node:crypto";

export interface StlMetadata {
  file: string;
  size_bytes: number;
  sha256: string;
  triangles: number;
  bbox_mm: {
    min: [number, number, number];
    max: [number, number, number];
    size: [number, number, number];
  };
}

export function inspectStl(absPath: string): StlMetadata {
  const buf = fs.readFileSync(absPath);
  const sha256 = crypto.createHash("sha256").update(buf).digest("hex");

  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  let triangles = 0;

  const isBinary = buf.length >= 84 && 84 + buf.readUInt32LE(80) * 50 === buf.length;

  if (isBinary) {
    triangles = buf.readUInt32LE(80);
    let offset = 84;
    for (let i = 0; i < triangles; i++) {
      // skip normal (12 bytes)
      offset += 12;
      for (let v = 0; v < 3; v++) {
        const x = buf.readFloatLE(offset);
        const y = buf.readFloatLE(offset + 4);
        const z = buf.readFloatLE(offset + 8);
        offset += 12;
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (z < minZ) minZ = z;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
        if (z > maxZ) maxZ = z;
      }
      offset += 2; // attribute byte count
    }
  } else {
    const text = buf.toString("utf8");
    const lines = text.split(/\r?\n/);
    for (const raw of lines) {
      const line = raw.trim();
      if (line.startsWith("vertex ")) {
        const parts = line.split(/\s+/);
        const x = Number(parts[1]);
        const y = Number(parts[2]);
        const z = Number(parts[3]);
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (z < minZ) minZ = z;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
        if (z > maxZ) maxZ = z;
      } else if (line.startsWith("endfacet")) {
        triangles++;
      }
    }
  }

  const r = (n: number) => (Number.isFinite(n) ? Math.round(n * 100) / 100 : 0);
  return {
    file: absPath,
    size_bytes: buf.length,
    sha256,
    triangles,
    bbox_mm: {
      min: [r(minX), r(minY), r(minZ)],
      max: [r(maxX), r(maxY), r(maxZ)],
      size: [r(maxX - minX), r(maxY - minY), r(maxZ - minZ)],
    },
  };
}
