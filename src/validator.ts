import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { LoadedWorkspace } from "./loader.ts";
import { evaluateHarnesses } from "./harness.ts";
import { evaluateStackups } from "./stackup.ts";

export interface ValidationIssue {
  severity: "error" | "warning" | "info";
  code: string;
  scope: string;
  message: string;
}

export interface ValidationReport {
  ok: boolean;
  errors: number;
  warnings: number;
  infos: number;
  issues: ValidationIssue[];
}

export function validateWorkspace(ws: LoadedWorkspace): ValidationReport {
  const issues: ValidationIssue[] = [];

  // 1. Load/schema errors
  for (const err of ws.load_errors) {
    issues.push({
      severity: "error",
      code: "LOAD_OR_SCHEMA",
      scope: err.file,
      message: err.message,
    });
  }

  // Track which parts are used in assemblies and which have 3D via instance geometry or harnesses
  const usedParts = new Set<string>();
  const partsWith3dViaAsm = new Set<string>();

  // 2. Assembly referential integrity
  for (const [asmId, loadedAsm] of ws.assemblies) {
    const seenSteps = new Set<number>();
    const seenStepIds = new Set<string>();
    const seenInstances = new Set<string>();

    for (const step of loadedAsm.assembly.steps) {
      if (seenSteps.has(step.step)) {
        issues.push({
          severity: "error",
          code: "DUPLICATE_STEP_NUM",
          scope: `assemblies/${asmId}`,
          message: `Duplicate step number ${step.step}`,
        });
      }
      seenSteps.add(step.step);

      if (seenStepIds.has(step.id)) {
        issues.push({
          severity: "error",
          code: "DUPLICATE_STEP_ID",
          scope: `assemblies/${asmId}`,
          message: `Duplicate step id "${step.id}"`,
        });
      }
      seenStepIds.add(step.id);

      for (const inst of step.instances) {
        if (seenInstances.has(inst.instance_id)) {
          issues.push({
            severity: "error",
            code: "DUPLICATE_INSTANCE_ID",
            scope: `assemblies/${asmId}/${step.id}`,
            message: `Duplicate instance_id "${inst.instance_id}"`,
          });
        }
        seenInstances.add(inst.instance_id);

        if (!ws.parts.has(inst.part_id)) {
          issues.push({
            severity: "error",
            code: "MISSING_PART_REF",
            scope: `assemblies/${asmId}/${step.id}`,
            message: `Instance "${inst.instance_id}" references unknown part_id "${inst.part_id}"`,
          });
        } else {
          usedParts.add(inst.part_id);
          if (inst.geometry && inst.geometry.length > 0) {
            partsWith3dViaAsm.add(inst.part_id);
          }
          if (inst.bonding) {
            for (const targetPid of [inst.bonding.sticks_to, inst.bonding.bonds_to, inst.bonding.presses_against].filter(Boolean) as string[]) {
              if (!ws.parts.has(targetPid)) {
                issues.push({
                  severity: "error",
                  code: "BONDING_UNKNOWN_PART",
                  scope: `assemblies/${asmId}/${step.id}/${inst.instance_id}`,
                  message: `Bonding references unknown part_id "${targetPid}"`,
                });
              }
            }
          }
        }
      }
    }

    // Evaluate electrical pinouts, mating, lengths, and bend radii for all harnesses
    const evaluatedHarnesses = evaluateHarnesses(ws, loadedAsm.assembly);
    for (const eh of evaluatedHarnesses) {
      if (eh.part_id && eh.points.length >= 2) {
        partsWith3dViaAsm.add(eh.part_id);
      }
      for (const hi of eh.issues) {
        issues.push(hi);
      }
    }

    // Evaluate adhesive/gasket stackup thicknesses & compression tolerances
    const evaluatedStackups = evaluateStackups(ws, loadedAsm.assembly);
    for (const es of evaluatedStackups) {
      for (const si of es.issues) {
        issues.push(si);
      }
    }
  }

  // 3. Orders referential integrity
  for (const order of ws.orders) {
    for (const item of order.items) {
      if (!ws.parts.has(item.part_id)) {
        issues.push({
          severity: "error",
          code: "ORDER_MISSING_PART",
          scope: `orders/${order.id}`,
          message: `Order "${order.id}" references unknown part_id "${item.part_id}"`,
        });
      }
    }
  }

  // 4. Decision ADR referential integrity
  for (const dec of ws.decisions) {
    for (const pid of dec.parts) {
      if (!ws.parts.has(pid)) {
        issues.push({
          severity: "warning",
          code: "DECISION_UNKNOWN_PART",
          scope: dec.file,
          message: `Decision ${dec.id} references unknown part_id "${pid}"`,
        });
      }
    }
  }

  // 5. Part-level checks: orphans, missing pricing, invariants, KiCad manifest drift
  for (const [partId, lp] of ws.parts) {
    const p = lp.part;

    if (!usedParts.has(partId) && p.status !== "deprecated") {
      issues.push({
        severity: "warning",
        code: "ORPHAN_PART",
        scope: `parts/${partId}`,
        message: `Part "${partId}" is not used in any assembly`,
      });
    }

    if (p.pricing.length === 0 && p.status !== "deprecated") {
      issues.push({
        severity: "warning",
        code: "MISSING_PRICING",
        scope: `parts/${partId}`,
        message: `Part "${partId}" has no supplier pricing quotes`,
      });
    }

    if (!p.model && !partsWith3dViaAsm.has(partId) && p.kind !== "consumable") {
      issues.push({
        severity: "info",
        code: "NO_3D_MODEL",
        scope: `parts/${partId}`,
        message: `Part "${partId}" (${p.kind}) has no 3D model or primitive defined`,
      });
    }

    // Producer staleness check: prefer SHA-256 hash in transforms.json (immune to git checkout mtime drift),
    // falling back to mtime comparison for CAD/PCB producers without a hash manifest.
    if (p.producer && lp.stl_meta && p.status !== "deprecated") {
      const srcPath =
        p.producer.type === "cad_code"
          ? path.resolve(lp.dir, p.producer.script)
          : p.producer.pcb_path ? path.resolve(lp.dir, p.producer.pcb_path) : undefined;
      if (srcPath && fs.existsSync(srcPath)) {
        let checkedByHash = false;
        if (p.producer.type === "cad_code") {
          const tfPath = path.join(path.dirname(lp.stl_meta.file), "transforms.json");
          if (fs.existsSync(tfPath)) {
            try {
              const tf = JSON.parse(fs.readFileSync(tfPath, "utf8")) as { script_sha256?: string };
              if (tf.script_sha256) {
                checkedByHash = true;
                const curHash = crypto.createHash("sha256").update(fs.readFileSync(srcPath)).digest("hex");
                if (curHash !== tf.script_sha256) {
                  issues.push({
                    severity: "warning",
                    code: "PRODUCER_STALE",
                    scope: `parts/${partId}`,
                    message: `Source (${path.basename(srcPath)}) SHA-256 changed since last CAD export — refresh the mesh`,
                  });
                }
              }
            } catch {
              // fall back to mtime
            }
          }
        }
        if (!checkedByHash) {
          const srcMtime = fs.statSync(srcPath).mtimeMs;
          const stlMtime = fs.statSync(lp.stl_meta.file).mtimeMs;
          if (srcMtime > stlMtime + 5000) {
            issues.push({
              severity: "warning",
              code: "PRODUCER_STALE",
              scope: `parts/${partId}`,
              message: `Source (${path.basename(srcPath)}) is newer than exported 3D STL — refresh the mesh`,
            });
          }
        }
      }
    }

    // KiCad manifest SHA-256 drift detection
    if (lp.manifest_checks) {
      for (const mc of lp.manifest_checks) {
        if (!mc.ok) {
          issues.push({
            severity: "warning",
            code: "KICAD_MANIFEST_DRIFT",
            scope: `parts/${partId}`,
            message: `Release manifest drift on "${mc.file}": ${mc.reason}`,
          });
        }
      }
    }

    // Executable invariants
    for (const inv of p.invariants) {
      if (!inv.rule) continue;

      if (inv.rule.type === "kicad_bom_value") {
        const bom = lp.kicad_bom ?? [];
        const match = bom.find((line) => line.designators.includes(inv.rule!.type === "kicad_bom_value" ? inv.rule!.designator : ""));
        if (!match) {
          issues.push({
            severity: inv.severity,
            code: `INVARIANT_${inv.id}`,
            scope: `parts/${partId}`,
            message: `Invariant "${inv.id}" failed: designator ${inv.rule.designator} not found in KiCad BOM (${inv.description})`,
          });
        } else {
          if (inv.rule.expected_comment && match.comment !== inv.rule.expected_comment) {
            issues.push({
              severity: inv.severity,
              code: `INVARIANT_${inv.id}`,
              scope: `parts/${partId}`,
              message: `Invariant "${inv.id}" failed: ${inv.rule.designator} comment is "${match.comment}", expected "${inv.rule.expected_comment}" (${inv.description})`,
            });
          }
          if (inv.rule.expected_lcsc && match.lcsc !== inv.rule.expected_lcsc) {
            issues.push({
              severity: inv.severity,
              code: `INVARIANT_${inv.id}`,
              scope: `parts/${partId}`,
              message: `Invariant "${inv.id}" failed: ${inv.rule.designator} LCSC is "${match.lcsc}", expected "${inv.rule.expected_lcsc}" (${inv.description})`,
            });
          }
        }
      } else if (inv.rule.type === "file_exists") {
        const target = path.resolve(lp.dir, inv.rule.path);
        if (!fs.existsSync(target)) {
          issues.push({
            severity: inv.severity,
            code: `INVARIANT_${inv.id}`,
            scope: `parts/${partId}`,
            message: `Invariant "${inv.id}" failed: required file missing (${inv.rule.path})`,
          });
        }
      }
    }
  }

  const errors = issues.filter((i) => i.severity === "error").length;
  const warnings = issues.filter((i) => i.severity === "warning").length;
  const infos = issues.filter((i) => i.severity === "info").length;

  return {
    ok: errors === 0,
    errors,
    warnings,
    infos,
    issues,
  };
}
