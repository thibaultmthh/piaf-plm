import { describe, it } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadWorkspace } from "../src/loader.ts";
import { validateWorkspace } from "../src/validator.ts";
import { selectBestQuote } from "../src/pricing.ts";
import { buildBundle, compareAssembliesNewestFirst, selectPrimaryAssemblyId } from "../src/builder.ts";
import { evaluateHarnesses } from "../src/harness.ts";
import { parsePart } from "../src/schema.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLM_ROOT = path.resolve(__dirname, "..", "examples", "piaf");

describe("Piaf PLM Workspace", () => {
  it("loads all parts, assemblies, orders, and decisions with zero errors", () => {
    const ws = loadWorkspace(PLM_ROOT);
    assert.equal(ws.load_errors.length, 0, `Load errors: ${JSON.stringify(ws.load_errors)}`);
    assert.ok(ws.parts.size >= 24, `Expected >= 24 parts, got ${ws.parts.size}`);
    assert.ok(ws.assemblies.has("piaf_v13"));
    assert.ok(ws.decisions.length >= 4);
    assert.ok(ws.orders.length >= 7);

    const report = validateWorkspace(ws);
    assert.equal(report.ok, true, `Validation failed: ${JSON.stringify(report.issues)}`);
    assert.equal(report.errors, 0);
  });

  it("ingests KiCad sub-BOM and detects manifest SHA-256 drift", () => {
    const ws = loadWorkspace(PLM_ROOT);
    const mb = ws.parts.get("pcba_motherboard_v11");
    assert.ok(mb);
    assert.ok((mb.kicad_bom?.length ?? 0) > 25, "Expected motherboard KiCad BOM lines");

    // Verify designator filtering excludes USB-C (U_) and Buttons (B_)
    const allDesignators = mb.kicad_bom!.flatMap((l) => l.designators);
    assert.ok(allDesignators.includes("R1"));
    assert.ok(allDesignators.includes("U3"));
    assert.ok(!allDesignators.some((d) => d.startsWith("U_")), "U_ should be filtered to pcba_usbc_v11");
    assert.ok(!allDesignators.some((d) => d.startsWith("B_")), "B_ should be filtered to pcba_buttons_v11");

    const usbc = ws.parts.get("pcba_usbc_v11");
    assert.ok(usbc?.kicad_bom?.some((l) => l.designators.includes("U_J1")));

    assert.ok(mb.manifest_checks?.length);
    assert.ok(mb.manifest_checks.every(check => check.ok));
    mb.manifest_checks[0].ok = false;
    assert.ok(validateWorkspace(ws).issues.some(i => i.code === "KICAD_MANIFEST_DRIFT"));
  });

  it("selects cheapest production vendor per build quantity tier across currencies", () => {
    const ws = loadWorkspace(PLM_ROOT);
    const sen66 = ws.parts.get("sen66_sensor")!.part;
    const fx = { CNY_TO_EUR: 0.1389, USD_TO_EUR: 0.92 };

    const q1 = selectBestQuote(sen66.pricing, 1, fx);
    const q100 = selectBestQuote(sen66.pricing, 100, fx);
    assert.ok(q1 && q100);
    assert.equal(q1.vendor, "Example A");
    assert.equal(q100.vendor, "Example B");
    assert.equal(q100.unit_eur, 45 * fx.USD_TO_EUR);
    const body = ws.parts.get("enclosure_body_cnc_v13")!.part;
    assert.equal(selectBestQuote(body.pricing, 1, fx)?.vendor, "Example A");
    assert.equal(selectBestQuote(body.pricing, 100, fx)?.vendor, "Example B");

    // Primary assembly must resolve to active piaf_v13, not historical piaf_v12
    const primaryId = selectPrimaryAssemblyId([...ws.assemblies.values()].map((a) => a.assembly));
    assert.equal(primaryId, "piaf_v13");
  });

  it("rejects invalid pricing.link URL in strict part schema", () => {
    assert.throws(() => {
      parsePart({
        id: "test_part",
        name: "Test Part",
        kind: "cots",
        pricing: [
          { vendor: "Test", currency: "EUR", link: "not-a-url", tiers: [{ qty: 1, unit: 10 }] },
        ],
      });
    }, /Invalid pricing\.link/);
  });

  it("fails validation when a KiCad BOM invariant is violated", () => {
    const ws = loadWorkspace(PLM_ROOT);
    const mb = ws.parts.get("pcba_motherboard_v11")!;
    // Simulate R1 drifting to 3.3k in the ingested BOM
    const r1Line = mb.kicad_bom!.find((l) => l.designators.includes("R1"))!;
    r1Line.comment = "3.3k";

    const report = validateWorkspace(ws);
    assert.equal(report.ok, false);
    assert.ok(report.issues.some((i) => i.code === "INVARIANT_R1_VBUS_2K2" && i.severity === "error"));
  });

  it("validates all 8 Piaf harnesses and catches reversed USB, Qwiic power short, and too-short cable", () => {
    const ws = loadWorkspace(PLM_ROOT);
    const asm = ws.assemblies.get("piaf_v13")!.assembly;
    assert.equal(asm.harnesses.length, 8);

    // 1. Clean state passes
    const clean = validateWorkspace(ws);
    assert.equal(clean.ok, true);

    // 2. Reversing USB-C 6P cable silently swaps USB_DP <-> USB_DN -> caught as PIN_MISMATCH!
    const usbc = asm.harnesses.find((h) => h.id === "h_usbc_gh6")!;
    usbc.wiring = "reversed";
    const rUsbc = validateWorkspace(ws);
    assert.equal(rUsbc.ok, false);
    assert.ok(rUsbc.issues.some((i) => i.code === "PIN_MISMATCH" && i.message.includes("USB_DP")));
    usbc.wiring = "1-to-1";

    // 3. Reversing Qwiic ALS cable shorts GND -> I2C_SCL -> caught as POWER_SHORT!
    const als = asm.harnesses.find((h) => h.id === "h_als_qwiic")!;
    als.wiring = "reversed";
    const rAls = validateWorkspace(ws);
    assert.equal(rAls.ok, false);
    assert.ok(rAls.issues.some((i) => i.code === "POWER_SHORT" && i.message.includes("GND")));
    als.wiring = "1-to-1";

    // 4. Too-short speaker cable -> caught as CABLE_TOO_SHORT!
    const spk = asm.harnesses.find((h) => h.id === "h_speaker_gh2")!;
    spk.length_mm = 12;
    const rSpk = validateWorkspace(ws);
    assert.equal(rSpk.ok, false);
    assert.ok(rSpk.issues.some((i) => i.code === "CABLE_TOO_SHORT"));
  });

  it("validates adhesive & foam stackups and catches overfill and missing gasket preload", () => {
    const ws = loadWorkspace(PLM_ROOT);
    const asm = ws.assemblies.get("piaf_v13")!.assembly;
    assert.equal(asm.stackups.length, 5);

    // 1. Clean state has 0 stackup errors
    assert.equal(validateWorkspace(ws).ok, true);

    // 2. Overfill: if E-Ink->PCB tape is 0.40mm in a 0.27mm gap -> STACKUP_OVERFILL error!
    const bond = asm.stackups.find((s) => s.id === "eink_to_pcb_bond")!;
    bond.layers[0].compressed_mm = 0.35;
    const rOver = validateWorkspace(ws);
    assert.equal(rOver.ok, false);
    assert.ok(rOver.issues.some((i) => i.code === "STACKUP_OVERFILL" && i.severity === "error"));
    bond.layers[0].compressed_mm = 0.13;

    // 3. Under-compression: if SEN66 gasket is 1.0mm nominal in a 1.25mm gap -> STACKUP_NO_PRELOAD warning!
    const seal = asm.stackups.find((s) => s.id === "sen66_backplate_seal")!;
    seal.layers[0].nominal_mm = 1.0;
    const rPre = validateWorkspace(ws);
    assert.ok(rPre.issues.some((i) => i.code === "STACKUP_NO_PRELOAD" && i.severity === "warning"));
  });

  it("resolves multi-assembly inheritance (piaf_v12 extends piaf_v13)", () => {
    const ws = loadWorkspace(PLM_ROOT);
    assert.ok(ws.assemblies.has("piaf_v13"));
    assert.ok(ws.assemblies.has("piaf_v12"));

    const v12Asm = ws.assemblies.get("piaf_v12")!.assembly;
    const partIds = new Set(v12Asm.steps.flatMap((s) => s.instances.map((i) => i.part_id)));
    assert.ok(partIds.has("enclosure_body_cnc_v12"), "piaf_v12 should use enclosure_body_cnc_v12");
    assert.ok(!partIds.has("enclosure_body_cnc_v13"), "piaf_v12 should not use V13 body");

    const v13Body = ws.parts.get("enclosure_body_cnc_v13")!.part;
    assert.equal(v13Body.model?.type, "stl");
  });

  it("exits and enters every harness straight along its connector exit_dir", () => {
    const ws = loadWorkspace(PLM_ROOT);
    const asm = ws.assemblies.get("piaf_v13")!.assembly;
    const harnesses = evaluateHarnesses(ws, asm);

    const norm = (v: [number, number, number]): [number, number, number] => {
      const l = Math.hypot(v[0], v[1], v[2]) || 1;
      return [v[0] / l, v[1] / l, v[2] / l];
    };
    const dot = (a: [number, number, number], b: [number, number, number]) =>
      a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

    for (const h of harnesses) {
      assert.ok(h.points.length >= 4, `${h.id} should have sampled points`);
      const fromPart = ws.parts.get(h.from.part_id)!.part;
      const toPart = ws.parts.get(h.to.part_id)!.part;
      const fromConn = fromPart.connectors.find((c) => c.id === h.from.connector_id)!;
      const toConn = toPart.connectors.find((c) => c.id === h.to.connector_id)!;

      const startSeg: [number, number, number] = [
        h.points[1][0] - h.points[0][0],
        h.points[1][1] - h.points[0][1],
        h.points[1][2] - h.points[0][2],
      ];
      const endSeg: [number, number, number] = [
        h.points[h.points.length - 2][0] - h.points[h.points.length - 1][0],
        h.points[h.points.length - 2][1] - h.points[h.points.length - 1][1],
        h.points[h.points.length - 2][2] - h.points[h.points.length - 1][2],
      ];

      assert.ok(
        dot(norm(startSeg), norm(fromConn.exit_dir)) > 0.995,
        `${h.id} start direction ${JSON.stringify(norm(startSeg))} does not match ${fromConn.id} exit_dir ${JSON.stringify(fromConn.exit_dir)}`
      );
      assert.ok(
        dot(norm(endSeg), norm(toConn.exit_dir)) > 0.995,
        `${h.id} end direction ${JSON.stringify(norm(endSeg))} does not match ${toConn.id} exit_dir ${JSON.stringify(toConn.exit_dir)}`
      );
    }
  });

  it("orders bundle assemblies newest-first and sets primary_assembly_id to latest version", () => {
    const ws = loadWorkspace(PLM_ROOT);
    const outDir = path.join(PLM_ROOT, "dist");
    const bundle = buildBundle(ws, outDir);
    const keys = Object.keys(bundle.assemblies);
    assert.equal(bundle.primary_assembly_id, "piaf_v13");
    assert.equal(keys[0], "piaf_v13");
    assert.ok(keys.indexOf("piaf_v13") < keys.indexOf("piaf_v12"));
    assert.ok(
      compareAssembliesNewestFirst(
        { id: "piaf_v14", rev: "V14", status: "locked" },
        { id: "piaf_v13", rev: "V13", status: "locked" }
      ) < 0
    );
  });
});
