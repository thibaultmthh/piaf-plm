import { PLM_ROOT } from "./workspace.ts";
import path from "node:path";
import { loadWorkspace } from "./loader.ts";
import { validateWorkspace } from "./validator.ts";
import { buildBundle, BUILD_QUANTITIES, selectPrimaryAssemblyId } from "./builder.ts";
import { runCollisionCheck, hasCollisionIssues } from "./collision.ts";
import { buildLcscSourcing, refreshLcscCache } from "./lcsc.ts";
import { generateWiringSvg } from "./wiring.ts";
import { evaluateHarnesses } from "./harness.ts";
import fs from "node:fs";

const DIST_DIR = path.join(PLM_ROOT, "dist");

const [cmd = "check", ...args] = process.argv.slice(2);
const asJson = args.includes("--json");

function getFlag(name: string): string | undefined {
  const idx = args.indexOf(name);
  return idx >= 0 ? args[idx + 1] : undefined;
}

const ws = loadWorkspace(PLM_ROOT);

switch (cmd) {
  case "check": {
    const report = validateWorkspace(ws);
    if (asJson) {
      console.log(JSON.stringify(report, null, 2));
    } else {
      console.log(`PLM Check: ${report.ok ? "PASS" : "FAIL"} (${report.errors} errors, ${report.warnings} warnings, ${report.infos} info)`);
      for (const issue of report.issues) {
        const tag = issue.severity === "error" ? "ERR " : issue.severity === "warning" ? "WARN" : "INFO";
        console.log(`  [${tag}] (${issue.code}) ${issue.scope}: ${issue.message}`);
      }
    }
    process.exit(report.ok ? 0 : 1);
  }

  case "build": {
    const bundle = buildBundle(ws, DIST_DIR);
    if (asJson) {
      console.log(JSON.stringify({ ok: bundle.validation.ok, out: DIST_DIR, validation: bundle.validation }, null, 2));
    } else {
      const asmCount = Object.keys(bundle.assemblies).length;
      const partCount = Object.keys(bundle.parts).length;
      console.log(`Built PLM bundle -> ${path.relative(PLM_ROOT, DIST_DIR)}/product.bundle.json`);
      console.log(`  Parts: ${partCount} | Assemblies: ${asmCount} | Orders: ${bundle.orders.length} | Decisions: ${bundle.decisions.length}`);
      console.log(`  Validation: ${bundle.validation.ok ? "PASS" : "FAIL"} (${bundle.validation.errors} errors, ${bundle.validation.warnings} warnings)`);
    }
    process.exit(bundle.validation.ok ? 0 : 1);
  }

  case "bom": {
    const qty = Number(getFlag("--qty") ?? "1");
    const bundle = buildBundle(ws, DIST_DIR);
    const asmId = getFlag("--assembly") ?? selectPrimaryAssemblyId(Object.values(bundle.assemblies)) ?? "";
    const asm = bundle.assemblies[asmId];
    if (!asm) {
      console.error(`Assembly not found: ${asmId}`);
      process.exit(1);
    }
    const nearestQty = BUILD_QUANTITIES.reduce((prev, cur) => (cur <= qty ? cur : prev), 1);
    if (asJson) {
      console.log(JSON.stringify({ assembly: asmId, build_qty: nearestQty, cogs_eur: asm.cogs_eur_by_qty[nearestQty], lines: asm.bom }, null, 2));
    } else {
      console.log(`BOM for ${asm.name} (${asm.rev}) @ Qty ${nearestQty}:`);
      console.log(`  Mandatory COGS: €${asm.cogs_eur_by_qty[nearestQty].mandatory} | With optional: €${asm.cogs_eur_by_qty[nearestQty].with_optional}`);
      for (const l of asm.bom) {
        const q = l.quotes_by_build_qty[nearestQty];
        const cost = q ? `€${(q.unit_eur * l.qty_per_unit).toFixed(2)}` : "unpriced";
        console.log(`  - ${l.part_id.padEnd(24)} x${String(l.qty_per_unit).padEnd(4)} ${cost.padEnd(9)} ${q ? q.vendor : ""}`);
      }
    }
    break;
  }

  case "impact": {
    const partId = args.find((a) => !a.startsWith("--"));
    if (!partId) {
      console.error("Usage: pnpm impact <part_id> [--json]");
      process.exit(1);
    }
    const lp = ws.parts.get(partId);
    if (!lp) {
      console.error(`Unknown part_id: ${partId}`);
      process.exit(1);
    }
    const steps: Array<{ assembly: string; step: number; title: string; instance_id: string }> = [];
    for (const [asmId, la] of ws.assemblies) {
      for (const s of la.assembly.steps) {
        for (const inst of s.instances) {
          if (inst.part_id === partId) {
            steps.push({ assembly: asmId, step: s.step, title: s.title, instance_id: inst.instance_id });
          }
        }
      }
    }
    const relatedOrders = ws.orders.filter((o) => o.items.some((i) => i.part_id === partId));
    const relatedDecisions = ws.decisions.filter((d) => d.parts.includes(partId));
    const result = {
      part_id: partId,
      name: lp.part.name,
      kind: lp.part.kind,
      status: lp.part.status,
      assembly_steps: steps,
      orders: relatedOrders.map((o) => ({ id: o.id, batch: o.batch, status: o.status })),
      decisions: relatedDecisions.map((d) => ({ id: d.id, title: d.title, file: d.file })),
      invariants: lp.part.invariants,
    };
    console.log(JSON.stringify(result, null, 2));
    break;
  }

  case "query": {
    const filterKind = getFlag("--kind");
    const filterStatus = getFlag("--status");
    const missingPricing = args.includes("--missing-pricing");
    const missingModel = args.includes("--missing-model");

    const matches = [...ws.parts.values()]
      .filter((lp) => (!filterKind || lp.part.kind === filterKind))
      .filter((lp) => (!filterStatus || lp.part.status === filterStatus))
      .filter((lp) => (!missingPricing || lp.part.pricing.length === 0))
      .filter((lp) => (!missingModel || (!lp.part.model && lp.part.kind !== "consumable")))
      .map((lp) => ({
        id: lp.part.id,
        name: lp.part.name,
        kind: lp.part.kind,
        category: lp.part.category,
        status: lp.part.status,
        has_model: Boolean(lp.part.model),
        quotes: lp.part.pricing.length,
        docs: lp.markdown_files.map((m) => m.name),
      }));

    console.log(JSON.stringify({ count: matches.length, parts: matches }, null, 2));
    break;
  }

  case "collisions": {
    const tol = Number(getFlag("--tol") ?? "0.15");
    const asmId = getFlag("--assembly") ?? selectPrimaryAssemblyId([...ws.assemblies.values()].map((a) => a.assembly)) ?? "";
    const la = ws.assemblies.get(asmId);
    if (!la) { console.error(`Assembly not found: ${asmId}`); process.exit(1); }
    const report = runCollisionCheck(ws, la.assembly, tol);
    if (asJson) {
      console.log(JSON.stringify(report, null, 2));
    } else {
      console.log(`3D Collision Check (${asmId}, tol=${tol} mm): ${report.hard_collisions} hard collisions, ${report.intentional_contacts} intentional contacts, ${report.floating_adhesives.length} floating adhesives, ${report.blocked_connectors.length} blocked connectors, ${report.clearance_hits.length} clearance alerts (${report.checked_instances} meshes, ${report.checked_pairs} pairs)`);
      for (const h of report.clearance_hits) {
        console.log(`  [${h.margin_only ? "MARGIN" : "KEEPOUT"}] ${h.zone} vs ${h.instance} | ${h.phase} | local mm [${h.point_local_mm.join(",")}]`);
      }
      for (const p of report.pairs) {
        const tag = p.status === "collision" ? "COLLISION" : "CONTACT  ";
        console.log(`  [${tag}] ${p.a_part} <-> ${p.b_part} | ${p.overlap_tris} tris | bbox ${p.overlap_bbox.size.join("x")} mm @ [${p.overlap_bbox.center.join(",")}]`);
      }
      for (const fa of report.floating_adhesives) {
        console.log(`  [FLOATING ] ${fa.instance_id} ("${fa.label}") vs ${fa.target_part} | min=${fa.min_gap_mm} mm, max=${fa.max_gap_mm} mm`);
      }
      for (const bc of report.blocked_connectors) {
        console.log(`  [CONN BLK ] ${bc.part_id}.${bc.connector_id} (${bc.family}) blocked by ${bc.blocker_part} @ ${bc.hit_dist_mm} mm (needs ${bc.keepout_mm} mm) [${bc.hit_point.join(",")}]`);
      }
    }
    process.exit(hasCollisionIssues(report) ? 1 : 0);
  }

  case "wiring": {
    const asmId = getFlag("--assembly") ?? selectPrimaryAssemblyId([...ws.assemblies.values()].map((a) => a.assembly)) ?? "";
    const la = ws.assemblies.get(asmId);
    if (!la) { console.error(`Assembly not found: ${asmId}`); process.exit(1); }
    const harnesses = evaluateHarnesses(ws, la.assembly);
    const svg = generateWiringSvg(ws, la.assembly.name, la.assembly.rev, harnesses);
    fs.mkdirSync(DIST_DIR, { recursive: true });
    const outPath = path.join(DIST_DIR, "WIRING.svg");
    fs.writeFileSync(outPath, svg);
    console.log(`Generated ${path.relative(PLM_ROOT, outPath)} (${harnesses.length} harnesses)`);
    break;
  }

  case "lcsc": {
    const doRefresh = args.includes("--refresh");
    const initial = buildLcscSourcing(ws);
    if (doRefresh) {
      const codes = initial.parts.map((p) => p.lcsc);
      console.log(`Refreshing ${codes.length} LCSC parts from JLCPCB API...`);
      const res = await refreshLcscCache(PLM_ROOT, codes);
      console.log(`  Synced: ${res.ok} ok, ${res.failed} failed -> ${path.relative(PLM_ROOT, res.cachePath)}`);
    }
    const summary = buildLcscSourcing(ws);
    if (asJson) {
      console.log(JSON.stringify(summary, null, 2));
    } else {
      console.log(`LCSC / JLCPCB SMT Sourcing: ${summary.unique_parts} unique (${summary.basic_parts} Basic, ${summary.extended_parts} Extended, $${summary.extended_feeder_fee_usd} feeder fees) | ${summary.total_placements} placements | ${summary.flagged_risk_count} flagged`);
      for (const p of summary.parts.filter((x) => x.risk !== "ok")) {
        console.log(`  [RISK:${p.risk}] ${p.lcsc} (${p.mpn}) x${p.qty_per_panel}: ${p.risk_note}`);
      }
    }
    break;
  }

  default:
    console.error(`Unknown command: ${cmd}. Use: build | check | bom | impact <part_id> | query | collisions | wiring | lcsc`);
    process.exit(1);
}
