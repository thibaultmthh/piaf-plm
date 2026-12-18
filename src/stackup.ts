import type { Assembly } from "./schema.ts";
import type { LoadedWorkspace } from "./loader.ts";
import type { ValidationIssue } from "./validator.ts";

export interface EvaluatedStackup {
  id: string;
  name: string;
  step?: number;
  between: [string, string];
  available_gap_mm: number;
  total_nominal_mm: number;
  total_compressed_mm: number;
  clearance_mm: number;
  compression_pct: number;
  require_compression: boolean;
  ok: boolean;
  layers: Array<{
    part_id: string;
    label?: string;
    nominal_mm: number;
    compressed_mm: number;
  }>;
  issues: ValidationIssue[];
}

export function evaluateStackups(ws: LoadedWorkspace, asm: Assembly): EvaluatedStackup[] {
  const out: EvaluatedStackup[] = [];
  const r2 = (n: number) => Math.round(n * 100) / 100;

  for (const st of asm.stackups ?? []) {
    const issues: ValidationIssue[] = [];
    const scope = `assemblies/${asm.id}/stackups/${st.id}`;

    for (const pid of [...st.between, ...st.layers.map((l) => l.part_id)]) {
      if (!ws.parts.has(pid)) {
        issues.push({
          severity: "error",
          code: "STACKUP_UNKNOWN_PART",
          scope,
          message: `Stackup references unknown part_id "${pid}"`,
        });
      }
    }

    const totalNom = r2(st.layers.reduce((a, b) => a + b.nominal_mm, 0));
    const totalCmp = r2(st.layers.reduce((a, b) => a + b.compressed_mm, 0));
    const clearance = r2(st.available_gap_mm - totalCmp);

    // Effective compression % when squeezed into available_gap_mm (if nominal > gap)
    const compressionPct =
      totalNom > 0 && totalNom > st.available_gap_mm
        ? Math.round(((totalNom - st.available_gap_mm) / totalNom) * 1000) / 10
        : 0;

    if (totalCmp > st.available_gap_mm + 1e-6) {
      issues.push({
        severity: "error",
        code: "STACKUP_OVERFILL",
        scope,
        message: `Compressed stackup (${totalCmp} mm) exceeds available gap (${st.available_gap_mm} mm) by ${r2(totalCmp - st.available_gap_mm)} mm`,
      });
    }

    if (st.require_compression && totalNom <= st.available_gap_mm) {
      issues.push({
        severity: "warning",
        code: "STACKUP_NO_PRELOAD",
        scope,
        message: `Nominal thickness (${totalNom} mm) does not exceed gap (${st.available_gap_mm} mm) — gasket/foam will not compress or seal`,
      });
    }

    const maxPct = st.max_compression_pct ?? 50;
    if (compressionPct > maxPct) {
      issues.push({
        severity: "warning",
        code: "STACKUP_OVER_COMPRESSED",
        scope,
        message: `Compression ${compressionPct}% exceeds recommended max ${maxPct}% (risk of permanent set or PCB bow)`,
      });
    }

    out.push({
      id: st.id,
      name: st.name,
      step: st.step,
      between: st.between,
      available_gap_mm: st.available_gap_mm,
      total_nominal_mm: totalNom,
      total_compressed_mm: totalCmp,
      clearance_mm: clearance,
      compression_pct: compressionPct,
      require_compression: st.require_compression,
      ok: !issues.some((i) => i.severity === "error"),
      layers: st.layers,
      issues,
    });
  }

  return out;
}
