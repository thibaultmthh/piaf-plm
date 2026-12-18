import { PLM_ROOT } from "./workspace.ts";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { loadWorkspace } from "./loader.ts";
import { validateWorkspace } from "./validator.ts";
import { runCollisionCheck, hasCollisionIssues } from "./collision.ts";
import { selectPrimaryAssemblyId } from "./builder.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DIST_DIR = path.join(PLM_ROOT, "dist");
const args = new Set(process.argv.slice(2));
const jsonMode = args.has("--json");


function main() {
  const ws = loadWorkspace(PLM_ROOT);
  const primaryId = selectPrimaryAssemblyId([...ws.assemblies.values()].map((a) => a.assembly));
  if (!primaryId) {
    console.error("ERROR: No primary assembly found.");
    process.exit(1);
  }
  const asm = ws.assemblies.get(primaryId)!.assembly;

  // 1. Core zero-drift validation (schema, invariants, harnesses, stackups, producer SHA-256)
  const validation = validateWorkspace(ws);

  // 2. 3D triangle-triangle collisions, floating adhesives & blocked connectors
  const collisions = runCollisionCheck(ws, asm, 0.25);

  // 3. Monte Carlo stackup simulation (via sim.ts stackups -> dist/sim-stackups.json)
  spawnSync(process.execPath, [path.join(__dirname, "sim.ts"), "stackups"], {
    cwd: PLM_ROOT, env: { ...process.env, PLM_ROOT },
    encoding: "utf8",
  });
  const mcPath = path.join(DIST_DIR, "sim-stackups.json");
  const monteCarlo = fs.existsSync(mcPath) ? JSON.parse(fs.readFileSync(mcPath, "utf8")) : null;

  const ok =
    ws.load_errors.length === 0 &&
    validation.ok &&
    !hasCollisionIssues(collisions);

  const report = {
    ok,
    assembly_id: primaryId,
    rev: asm.rev,
    mode: "workspace",
    gates: {
      validation: {
        ok: validation.ok,
        errors: validation.errors,
        warnings: validation.warnings,
        issues: validation.issues,
      },
      collisions: {
        ok:
          !hasCollisionIssues(collisions),
        clearance_hits: collisions.clearance_hits,
        hard_collisions: collisions.hard_collisions,
        intentional_contacts: collisions.intentional_contacts,
        floating_adhesives: collisions.floating_adhesives.length,
        blocked_connectors: collisions.blocked_connectors.length,
      },
      monte_carlo: monteCarlo
        ? {
            trials: monteCarlo.trials,
            stackups: monteCarlo.stackups,
          }
        : null,

    },
  };

  if (jsonMode) {
    console.log(JSON.stringify(report, null, 2));
  } else {
    console.log(`PLM Verify (${asm.id} / ${asm.rev}, mode=${report.mode}): ${ok ? "PASS" : "FAIL"}`);
    console.log(`  [1] Validation  : ${validation.ok ? "PASS" : "FAIL"} (${validation.errors} err, ${validation.warnings} warn)`);
    console.log(
      `  [2] Collisions  : ${report.gates.collisions.ok ? "PASS" : "FAIL"} (${collisions.hard_collisions} hard, ${collisions.floating_adhesives.length} floating, ${collisions.blocked_connectors.length} blocked, ${collisions.clearance_hits.length} keepouts)`
    );
    if (monteCarlo) {
      const warns = (monteCarlo.stackups as Array<{ ok: boolean }>).filter((s) => !s.ok).length;
      console.log(`  [3] Monte Carlo : ${monteCarlo.stackups.length} stackups @ N=${monteCarlo.trials} (${warns} warn)`);
    }
    for (const iss of validation.issues) {
      console.log(`  [${iss.severity.toUpperCase()}] (${iss.code}) ${iss.scope}: ${iss.message}`);
    }
  }

  process.exit(ok ? 0 : 1);
}

main();
