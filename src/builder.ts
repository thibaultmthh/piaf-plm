import fs from "node:fs";
import path from "node:path";
import type { LoadedWorkspace } from "./loader.ts";
import { evaluateHarnesses, type EvaluatedHarness } from "./harness.ts";
import { evaluateStackups, type EvaluatedStackup } from "./stackup.ts";
import { runCollisionCheck, type CollisionReport } from "./collision.ts";
import { generateWiringSvg } from "./wiring.ts";
import { buildLcscSourcing, type LcscSourcingSummary } from "./lcsc.ts";
import { selectBestQuote, type SelectedQuote } from "./pricing.ts";
import { validateWorkspace, type ValidationReport } from "./validator.ts";

export interface BomRollupLine {
  part_id: string;
  name: string;
  kind: string;
  category: string;
  status: string;
  unit: string;
  qty_per_unit: number;
  mandatory_qty: number;
  optional_qty: number;
  optional: boolean;
  steps: number[];
  quotes_by_build_qty: Record<number, SelectedQuote | null>;
  ordered_qty: number;
  received_qty: number;
}

export interface CadFeature {
  name: string;
  part_id: string;
  desc: string;
  center: [number, number, number];
  size: [number, number, number];
  bbox: [number, number, number, number, number, number];
}

export interface AssemblyBundle {
  id: string;
  name: string;
  rev: string;
  status: string;
  description?: string;
  fx_rates: { CNY_TO_EUR: number; USD_TO_EUR: number };
  steps: Array<{
    step: number;
    id: string;
    title: string;
    phase: string;
    doc_md?: string;
    tools: string[];
    instances: Array<{
      instance_id: string;
      part_id: string;
      label?: string;
      qty: number;
      transform?: { position: [number, number, number]; rotation: [number, number, number] };
      explode_vec: [number, number, number];
      color_override?: string;
      optional: boolean;
    }>;
    checks: Array<{ type: string; desc: string; critical: boolean }>;
  }>;
  bom: BomRollupLine[];
  harnesses: EvaluatedHarness[];
  stackups: EvaluatedStackup[];
  collisions: CollisionReport;
  cad_features: CadFeature[];
  wiring_svg: string;
  cogs_eur_by_qty: Record<number, { mandatory: number; with_optional: number; unpriced_count: number }>;
  total_mass_g: number;
}

export const BUILD_QUANTITIES = [1, 10, 50, 100, 500, 1000] as const;

export function compareAssembliesNewestFirst(
  a: { id: string; rev: string; status: string },
  b: { id: string; rev: string; status: string }
): number {
  const parseRevNum = (rev: string) => {
    const m = rev.match(/(\d+)/);
    return m ? Number(m[1]) : 0;
  };
  // Prefer active (in_progress / concept) over locked historical revisions, then highest rev number
  const rankStatus = (s: string) => (s === "in_progress" ? 2 : s === "concept" ? 1 : 0);
  return (
    rankStatus(b.status) - rankStatus(a.status) ||
    parseRevNum(b.rev) - parseRevNum(a.rev) ||
    b.id.localeCompare(a.id)
  );
}

export function selectPrimaryAssemblyId(
  assemblies: Iterable<{ id: string; rev: string; status: string }>
): string | undefined {
  const list = [...assemblies];
  if (list.length === 0) return undefined;
  list.sort(compareAssembliesNewestFirst);
  return list[0].id;
}

export function buildBundle(ws: LoadedWorkspace, outDir: string) {
  const validation: ValidationReport = validateWorkspace(ws);
  const assetsDir = path.join(outDir, "assets");
  fs.mkdirSync(assetsDir, { recursive: true });

  // Compute where_used and procurement totals per part
  const whereUsed = new Map<string, Array<{ assembly_id: string; step: number; instance_id: string; qty: number }>>();
  for (const [asmId, la] of ws.assemblies) {
    for (const s of la.assembly.steps) {
      for (const inst of s.instances) {
        const list = whereUsed.get(inst.part_id) ?? [];
        list.push({ assembly_id: asmId, step: s.step, instance_id: inst.instance_id, qty: inst.qty });
        whereUsed.set(inst.part_id, list);
      }
    }
  }

  const orderedQty = new Map<string, number>();
  const receivedQty = new Map<string, number>();
  for (const o of ws.orders) {
    if (o.status === "skipped" || o.status === "planned") continue;
    for (const item of o.items) {
      orderedQty.set(item.part_id, (orderedQty.get(item.part_id) ?? 0) + item.qty);
      if (o.status === "received") {
        receivedQty.set(item.part_id, (receivedQty.get(item.part_id) ?? 0) + item.qty);
      }
    }
  }

  // Copy STL assets into dist/assets/ and assemble parts list
  const partsOut: Record<string, unknown> = {};
  for (const [partId, lp] of ws.parts) {
    let assetUrl: string | undefined;
    if (lp.part.model?.type === "stl" && lp.stl_meta) {
      const targetName = `${partId}.stl`;
      const targetAbs = path.join(assetsDir, targetName);
      fs.copyFileSync(lp.stl_meta.file, targetAbs);
      assetUrl = `/assets/${targetName}`;
    }

    const linkedDecisions = ws.decisions
      .filter((d) => d.parts.includes(partId))
      .map((d) => ({ id: d.id, title: d.title, date: d.date, status: d.status }));

    // Collect downloadable fab & dev/print files (STEP, print STL, print plate)
    const fabFiles: Array<{ key: string; label: string; filename: string; rel_path: string; url: string }> = [];
    if (lp.part.producer?.type === "cad_code") {
      if (lp.part.producer.step_path) {
        const abs = path.resolve(lp.dir, lp.part.producer.step_path);
        if (fs.existsSync(abs)) {
          fabFiles.push({ key: "step", label: "Production STEP", filename: path.basename(abs), rel_path: lp.part.producer.step_path, url: `/fab/${partId}/step` });
        }
      }
      if (lp.part.producer.dev_outputs) {
        for (const [k, rel] of Object.entries(lp.part.producer.dev_outputs)) {
          const abs = path.resolve(lp.dir, rel);
          if (fs.existsSync(abs)) {
            fabFiles.push({ key: k, label: k.replace(/_/g, " ").toUpperCase(), filename: path.basename(abs), rel_path: rel, url: `/fab/${partId}/${k}` });
          }
        }
      }
    } else if (lp.part.producer?.type === "kicad_pcba" && lp.part.producer.step_path) {
      const abs = path.resolve(lp.dir, lp.part.producer.step_path);
      if (fs.existsSync(abs)) {
        fabFiles.push({ key: "step", label: "KiCad 3D STEP", filename: path.basename(abs), rel_path: lp.part.producer.step_path, url: `/fab/${partId}/step` });
      }
    }

    partsOut[partId] = {
      ...lp.part,
      rel_dir: lp.rel_dir,
      asset_url: assetUrl,
      fab_files: fabFiles,
      stl_meta: lp.stl_meta
        ? {
            triangles: lp.stl_meta.triangles,
            size_bytes: lp.stl_meta.size_bytes,
            sha256: lp.stl_meta.sha256,
            bbox_mm: lp.stl_meta.bbox_mm,
          }
        : undefined,
      markdown_files: lp.markdown_files,
      extra_files: lp.extra_files,
      kicad_bom: lp.kicad_bom,
      manifest_checks: lp.manifest_checks,
      where_used: whereUsed.get(partId) ?? [],
      linked_decisions: linkedDecisions,
    };
  }

  // Build assemblies + computed BOM + tiered COGS (ordered newest/primary first)
  const assembliesOut: Record<string, AssemblyBundle> = {};
  const sortedAssemblies = [...ws.assemblies.entries()].sort(([, a], [, b]) =>
    compareAssembliesNewestFirst(a.assembly, b.assembly)
  );
  for (const [asmId, la] of sortedAssemblies) {
    const asm = la.assembly;
    const fx = asm.fx_rates;
    const agg = new Map<
      string,
      { qty: number; mandatory_qty: number; optional_qty: number; optional: boolean; steps: Set<number> }
    >();

    let totalMass = 0;

    for (const s of asm.steps) {
      for (const inst of s.instances) {
        const cur = agg.get(inst.part_id) ?? { qty: 0, mandatory_qty: 0, optional_qty: 0, optional: true, steps: new Set<number>() };
        cur.qty += inst.qty;
        if (inst.optional) {
          cur.optional_qty += inst.qty;
        } else {
          cur.mandatory_qty += inst.qty;
          cur.optional = false;
        }
        cur.steps.add(s.step);
        agg.set(inst.part_id, cur);

        const lp = ws.parts.get(inst.part_id);
        if (lp?.part.mass_g && !inst.optional) {
          totalMass += lp.part.mass_g * inst.qty;
        }
      }
    }

    const bom: BomRollupLine[] = [];
    for (const [partId, info] of agg) {
      const lp = ws.parts.get(partId);
      if (!lp) continue;
      const quotesByQty: Record<number, SelectedQuote | null> = {};
      for (const bq of BUILD_QUANTITIES) {
        const totalNeeded = Math.ceil(info.qty * bq);
        quotesByQty[bq] = selectBestQuote(lp.part.pricing, totalNeeded, fx);
      }
      bom.push({
        part_id: partId,
        name: lp.part.name,
        kind: lp.part.kind,
        category: lp.part.category,
        status: lp.part.status,
        unit: lp.part.unit,
        qty_per_unit: info.qty,
        mandatory_qty: info.mandatory_qty,
        optional_qty: info.optional_qty,
        optional: info.optional,
        steps: [...info.steps].sort((a, b) => a - b),
        quotes_by_build_qty: quotesByQty,
        ordered_qty: orderedQty.get(partId) ?? 0,
        received_qty: receivedQty.get(partId) ?? 0,
      });
    }

    bom.sort((a, b) => a.category.localeCompare(b.category) || a.part_id.localeCompare(b.part_id));

    const cogsByQty: Record<number, { mandatory: number; with_optional: number; unpriced_count: number }> = {};
    for (const bq of BUILD_QUANTITIES) {
      let mandatory = 0;
      let withOptional = 0;
      let unpriced = 0;
      for (const line of bom) {
        const q = line.quotes_by_build_qty[bq];
        if (!q) {
          unpriced++;
          continue;
        }
        withOptional += q.unit_eur * line.qty_per_unit;
        if (line.mandatory_qty > 0) {
          mandatory += q.unit_eur * line.mandatory_qty;
        }
      }
      cogsByQty[bq] = {
        mandatory: Math.round(mandatory * 100) / 100,
        with_optional: Math.round(withOptional * 100) / 100,
        unpriced_count: unpriced,
      };
    }

    const evaluatedHarnesses = evaluateHarnesses(ws, asm);
    const evaluatedStackups = evaluateStackups(ws, asm);
    const collisions = runCollisionCheck(ws, asm, 0.15);
    const wiringSvg = generateWiringSvg(ws, asm.name, asm.rev, evaluatedHarnesses);

    // Load named CAD sub-features index exported by cad/build_piaf_cad.py (if present)
    let cadFeatures: CadFeature[] = [];
    const repoRoot = ws.root;
    const featCandidates = [
      path.join(repoRoot, "cad", "exports", asm.rev, "features.json"),
      path.join(repoRoot, "cad", "exports", "V13", "features.json"),
    ];
    for (const fp of featCandidates) {
      if (fs.existsSync(fp)) {
        try {
          const parsed = JSON.parse(fs.readFileSync(fp, "utf8"));
          if (Array.isArray(parsed?.features)) {
            cadFeatures = parsed.features;
            break;
          }
        } catch {
          // ignore malformed features.json
        }
      }
    }

    assembliesOut[asmId] = {
      id: asm.id,
      name: asm.name,
      rev: asm.rev,
      status: asm.status,
      description: asm.description,
      fx_rates: fx,
      steps: asm.steps.map((s) => ({
        step: s.step,
        id: s.id,
        title: s.title,
        phase: s.phase,
        doc_md: la.step_docs[s.id],
        tools: s.tools,
        instances: s.instances,
        checks: s.checks,
      })),
      bom,
      harnesses: evaluatedHarnesses,
      stackups: evaluatedStackups,
      collisions,
      cad_features: cadFeatures,
      wiring_svg: wiringSvg,
      cogs_eur_by_qty: cogsByQty,
      total_mass_g: Math.round(totalMass * 10) / 10,
    };
  }

  const lcscSourcing: LcscSourcingSummary = buildLcscSourcing(ws);

  const primaryId = selectPrimaryAssemblyId(Object.values(assembliesOut));

  const bundle = {
    schema_version: "0.2.0",
    generated_at: new Date().toISOString(),
    build_quantities: BUILD_QUANTITIES,
    primary_assembly_id: primaryId ?? null,
    validation,
    lcsc_sourcing: lcscSourcing,
    parts: partsOut,
    assemblies: assembliesOut,
    orders: ws.orders,
    decisions: ws.decisions,
  };

  fs.writeFileSync(path.join(outDir, "product.bundle.json"), JSON.stringify(bundle, null, 2));

  // Generate human-readable BOM.md, ASSEMBLY.md & WIRING.svg (never hand-edited!)
  const primaryAsm = primaryId ? assembliesOut[primaryId] : undefined;
  if (primaryAsm) {
    fs.writeFileSync(path.join(outDir, "WIRING.svg"), primaryAsm.wiring_svg);
    const bomLines: string[] = [
      `<!-- GENERATED BY plm build — DO NOT EDIT DIRECTLY -->`,
      `# ${primaryAsm.name} (${primaryAsm.rev}) — Computed BOM`,
      ``,
      `- **Parts:** ${primaryAsm.bom.length} unique lines`,
      `- **Estimated Mass:** ${primaryAsm.total_mass_g} g`,
      `- **Unit COGS (Mandatory):** Qty 1: **€${primaryAsm.cogs_eur_by_qty[1].mandatory}** · Qty 100: **€${primaryAsm.cogs_eur_by_qty[100].mandatory}** · Qty 1000: **€${primaryAsm.cogs_eur_by_qty[1000].mandatory}**`,
      ``,
      `| Part ID | Name | Kind | Qty | Unit | Qty 1 (€) | Qty 100 (€) | Best Vendor (Qty 1) | Status |`,
      `| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :---: |`,
    ];
    for (const line of primaryAsm.bom) {
      const q1 = line.quotes_by_build_qty[1];
      const q100 = line.quotes_by_build_qty[100];
      const estTag = q1?.confidence === "estimate" ? " *(est)*" : "";
      const vStr = q1 ? (q1.link ? `[${q1.vendor}](${q1.link})` : q1.vendor) + estTag : "—";
      bomLines.push(
        `| \`${line.part_id}\` | ${line.name}${line.optional ? " *(opt)*" : ""} | ${line.kind} | ${line.qty_per_unit} | ${line.unit} | ${q1 ? (q1.unit_eur * line.qty_per_unit).toFixed(2) : "—"} | ${q100 ? (q100.unit_eur * line.qty_per_unit).toFixed(2) : "—"} | ${vStr} | ${line.status} |`
      );
    }
    fs.writeFileSync(path.join(outDir, "BOM.md"), bomLines.join("\n") + "\n");

    const allTools = [...new Set(primaryAsm.steps.flatMap((s) => s.tools))];
    const asmLines: string[] = [
      `<!-- GENERATED BY plm build — DO NOT EDIT DIRECTLY -->`,
      `# ${primaryAsm.name} (${primaryAsm.rev}) — Assembly Guide`,
      ``,
      `- **Revision:** \`${primaryAsm.rev}\` (\`${primaryAsm.status}\`) · **Steps:** ${primaryAsm.steps.length} · **Estimated Mass:** ${primaryAsm.total_mass_g} g`,
      `- **Master Tool List:** ${allTools.join(" · ")}`,
      ``,
      `## Mounting Order Overview`,
      ``,
      `| Step | Phase | Operation |`,
      `| :---: | :--- | :--- |`,
      ...primaryAsm.steps.map((s) => `| **${s.step}** | ${s.phase} | ${s.title} |`),
      ``,
      `---`,
      ``,
    ];
    for (const s of primaryAsm.steps) {
      asmLines.push(`## Step ${s.step}: ${s.title}`);
      asmLines.push(`*Phase: ${s.phase}*`);
      asmLines.push(``);
      if (s.tools.length) asmLines.push(`**Tools:** ${s.tools.join(", ")}`);

      // Group identical part_ids cleanly while preserving labels & optional flags
      const grouped = new Map<string, { qty: number; unit: string; optional: boolean; labels: string[] }>();
      for (const inst of s.instances) {
        const partUnit = ws.parts.get(inst.part_id)?.part.unit ?? "pcs";
        const key = `${inst.part_id}::${inst.optional ? "opt" : "req"}`;
        const cur = grouped.get(key) ?? { qty: 0, unit: partUnit, optional: inst.optional, labels: [] };
        cur.qty += inst.qty;
        if (inst.label) cur.labels.push(inst.label);
        grouped.set(key, cur);
      }
      const partTokens = [...grouped.entries()].map(([key, g]) => {
        const partId = key.split("::")[0];
        const qtyStr = g.unit === "pcs" ? `×${g.qty}` : `(${g.qty} ${g.unit})`;
        const optTag = g.optional ? " *(optional)*" : "";
        return `\`${partId}\` ${qtyStr}${optTag}`;
      });
      asmLines.push(`**Parts:** ${partTokens.join(", ")}`);

      if (s.doc_md) {
        asmLines.push(``);
        asmLines.push(s.doc_md.trim());
      }
      if (s.checks.length) {
        asmLines.push(``);
        asmLines.push(`### Verification Checks`);
        for (const c of s.checks) {
          asmLines.push(`- [ ] ${c.critical ? "**[CRITICAL]** " : ""}\`[${c.type}]\` ${c.desc}`);
        }
      }
      asmLines.push(``);
      asmLines.push(`---`);
      asmLines.push(``);
    }
    fs.writeFileSync(path.join(outDir, "ASSEMBLY.md"), asmLines.join("\n") + "\n");
  }

  return bundle;
}
