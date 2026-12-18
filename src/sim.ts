import { PLM_ROOT } from "./workspace.ts";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { loadWorkspace } from "./loader.ts";
import { selectPrimaryAssemblyId } from "./builder.ts";

const DIST_DIR = path.join(PLM_ROOT, "dist");

function findKicadCli(): string | null {
  for (const candidate of [
    "kicad-cli",
    "/opt/homebrew/bin/kicad-cli",
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
  ]) {
    const r = spawnSync(candidate, ["--version"], { encoding: "utf8" });
    if (r.status === 0) return candidate;
  }
  return null;
}

interface EcadBoardResult {
  part_id: string;
  pcb_file: string;
  sch_file: string | null;
  erc?: { errors: number; warnings: number; exclusions: number; ok: boolean };
  drc?: { errors: number; warnings: number; unconnected: number; ok: boolean };
}

function runEcadSim() {
  const kicad = findKicadCli();
  if (!kicad) {
    console.error("ERROR: kicad-cli not found in PATH or /Applications/KiCad.");
    process.exit(1);
  }
  const ws = loadWorkspace(PLM_ROOT);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "piaf-kicad-sim-"));
  const results: EcadBoardResult[] = [];

  console.log(`KiCad ECAD Simulation (ERC + DRC via ${kicad})`);

  for (const [partId, lp] of ws.parts) {
    if (lp.part.producer?.type !== "kicad_pcba" || !lp.part.producer.pcb_path) continue;
    const pcbAbs = path.resolve(lp.dir, lp.part.producer.pcb_path);
    if (!fs.existsSync(pcbAbs)) continue;
    const schAbs = pcbAbs.replace(/\.kicad_pcb$/, ".kicad_sch");
    const hasSch = fs.existsSync(schAbs);

    const boardRes: EcadBoardResult = {
      part_id: partId,
      pcb_file: path.relative(path.dirname(PLM_ROOT), pcbAbs),
      sch_file: hasSch ? path.relative(path.dirname(PLM_ROOT), schAbs) : null,
    };

    if (hasSch) {
      const ercJson = path.join(tmpDir, `${partId}.erc.json`);
      spawnSync(kicad, ["sch", "erc", "--format", "json", "--severity-all", "-o", ercJson, schAbs], {
        encoding: "utf8",
      });
      if (fs.existsSync(ercJson)) {
        const data = JSON.parse(fs.readFileSync(ercJson, "utf8")) as {
          sheets?: Array<{ violations?: Array<{ severity?: string; excluded?: boolean }> }>;
        };
        let errors = 0, warnings = 0, exclusions = 0;
        for (const sh of data.sheets ?? []) {
          for (const v of sh.violations ?? []) {
            if (v.excluded) { exclusions++; continue; }
            if (v.severity === "error") errors++;
            else if (v.severity === "warning") warnings++;
          }
        }
        boardRes.erc = { errors, warnings, exclusions, ok: errors === 0 };
      }
    }

    const drcJson = path.join(tmpDir, `${partId}.drc.json`);
    spawnSync(kicad, ["pcb", "drc", "--format", "json", "--severity-all", "-o", drcJson, pcbAbs], {
      encoding: "utf8",
    });
    if (fs.existsSync(drcJson)) {
      const data = JSON.parse(fs.readFileSync(drcJson, "utf8")) as {
        violations?: Array<{ severity?: string; excluded?: boolean }>;
        unconnected_items?: Array<{ excluded?: boolean }>;
      };
      let errors = 0, warnings = 0;
      for (const v of data.violations ?? []) {
        if (v.excluded) continue;
        if (v.severity === "error") errors++;
        else if (v.severity === "warning") warnings++;
      }
      const unconnected = (data.unconnected_items ?? []).filter((u) => !u.excluded).length;
      boardRes.drc = { errors, warnings, unconnected, ok: errors === 0 && unconnected === 0 };
    }

    results.push(boardRes);
    const ercStr = boardRes.erc ? `ERC: ${boardRes.erc.errors} err / ${boardRes.erc.warnings} warn` : "ERC: n/a";
    const drcStr = boardRes.drc ? `DRC: ${boardRes.drc.errors} err / ${boardRes.drc.warnings} warn / ${boardRes.drc.unconnected} unconn` : "DRC: n/a";
    console.log(`  ${partId.padEnd(22)} | ${ercStr.padEnd(24)} | ${drcStr}`);
  }

  fs.rmSync(tmpDir, { recursive: true, force: true });
  fs.mkdirSync(DIST_DIR, { recursive: true });
  const outPath = path.join(DIST_DIR, "sim-ecad.json");
  fs.writeFileSync(outPath, JSON.stringify({ generated_at: new Date().toISOString(), kicad_cli: kicad, boards: results }, null, 2) + "\n");
  console.log(`  Wrote JSON report -> dist/sim-ecad.json`);
}

// Seeded PRNG (Mulberry32) + Box-Muller Gaussian for reproducible Monte Carlo tolerance stackups
function makeRng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function makeNormal(rng: () => number) {
  return () => {
    const u1 = Math.max(1e-12, rng());
    const u2 = rng();
    return Math.sqrt(-2.0 * Math.log(u1)) * Math.cos(2.0 * Math.PI * u2);
  };
}

function runStackupMonteCarlo(trials = 10000) {
  const ws = loadWorkspace(PLM_ROOT);
  const primaryId = selectPrimaryAssemblyId([...ws.assemblies.values()].map((a) => a.assembly));
  if (!primaryId) throw new Error("No primary assembly found");
  const asm = ws.assemblies.get(primaryId)!.assembly;
  const rng = makeRng(20261209);
  const randn = makeNormal(rng);

  console.log(`Monte Carlo Tolerance Stackup Simulation — ${asm.name} (${asm.rev}, N=${trials})`);

  const results = [];
  for (const st of asm.stackups) {
    // 3-sigma manufacturing tolerances: CNC/molded gap ±0.08 mm (or ±10% for tiny gaps <= 0.3 mm),
    // foam nominal ±10%, thin film/tape ±6%
    const gapTol3s = st.available_gap_mm <= 0.35 ? Math.min(0.05, st.available_gap_mm * 0.15) : 0.08;
    let overfillCount = 0;
    let noPreloadCount = 0;
    let overCompressCount = 0;
    let minMargin = Infinity;
    let maxMargin = -Infinity;
    let sumComp = 0;
    let maxComp = -Infinity;

    for (let k = 0; k < trials; k++) {
      const gap = Math.max(0.01, st.available_gap_mm + (randn() * gapTol3s) / 3);
      let nomSum = 0;
      let minCompressedSum = 0;
      for (const layer of st.layers) {
        const isFoam = layer.part_id.includes("foam");
        const tol3s = layer.nominal_mm * (isFoam ? 0.10 : 0.06);
        const nom = Math.max(0.005, layer.nominal_mm + (randn() * tol3s) / 3);
        const compRatio = layer.nominal_mm > 0 ? layer.compressed_mm / layer.nominal_mm : 1;
        nomSum += nom;
        minCompressedSum += nom * compRatio;
      }
      const margin = gap - minCompressedSum;
      if (margin < minMargin) minMargin = margin;
      if (margin > maxMargin) maxMargin = margin;
      if (margin < 0) overfillCount++;

      if (st.require_compression) {
        const compPct = ((nomSum - gap) / nomSum) * 100;
        sumComp += compPct;
        if (compPct > maxComp) maxComp = compPct;
        if (compPct <= 0) noPreloadCount++;
        if (st.max_compression_pct !== undefined && compPct > st.max_compression_pct) overCompressCount++;
      }
    }

    const pOverfill = +((overfillCount / trials) * 100).toFixed(2);
    const pNoPreload = +((noPreloadCount / trials) * 100).toFixed(2);
    const pOverComp = +((overCompressCount / trials) * 100).toFixed(2);
    const ok = st.require_compression
      ? pNoPreload < 1.0 && pOverComp < 5.0
      : pOverfill < 1.0;

    const rec = {
      id: st.id,
      step: st.step,
      available_gap_mm: st.available_gap_mm,
      gap_tol_3sigma_mm: +gapTol3s.toFixed(3),
      min_margin_mm: +minMargin.toFixed(3),
      max_margin_mm: +maxMargin.toFixed(3),
      p_overfill_pct: pOverfill,
      p_no_preload_pct: pNoPreload,
      p_over_compress_pct: pOverComp,
      mean_compression_pct: st.require_compression ? +(sumComp / trials).toFixed(1) : null,
      max_compression_pct_observed: st.require_compression ? +maxComp.toFixed(1) : null,
      ok,
    };
    results.push(rec);
    const extra = st.require_compression
      ? `comp=${rec.mean_compression_pct}% (max ${rec.max_compression_pct_observed}%, P(no-preload)=${pNoPreload}%, P(over-comp)=${pOverComp}%)`
      : `margin=[${rec.min_margin_mm}, ${rec.max_margin_mm}] mm, P(overfill)=${pOverfill}%`;
    console.log(`  [${ok ? "PASS" : "WARN"}] ${st.id.padEnd(25)} | ${extra}`);
  }

  fs.mkdirSync(DIST_DIR, { recursive: true });
  const outPath = path.join(DIST_DIR, "sim-stackups.json");
  fs.writeFileSync(outPath, JSON.stringify({ generated_at: new Date().toISOString(), assembly_id: primaryId, trials, stackups: results }, null, 2) + "\n");
  console.log(`  Wrote JSON report -> dist/sim-stackups.json`);
}

const mode = process.argv[2] ?? "all";
if (mode === "ecad") {
  runEcadSim();
} else if (mode === "stackups") {
  runStackupMonteCarlo(10000);
} else {
  runEcadSim();
  console.log("");
  runStackupMonteCarlo(10000);
}
