import fs from "node:fs";
import path from "node:path";
import {
  parseAssembly,
  parseOrdersFile,
  parsePart,
  type Assembly,
  type DecisionRecord,
  type Order,
  type Part,
} from "./schema.ts";
import { parseKicadBomCsv, verifyReleaseManifest, type KicadBomLine, type ManifestCheckResult } from "./kicad.ts";
import { inspectStl, type StlMetadata } from "./stl.ts";

export interface LoadedPart {
  part: Part;
  dir: string;
  rel_dir: string;
  markdown_files: Array<{ name: string; content: string }>;
  extra_files: string[];
  stl_meta?: StlMetadata;
  kicad_bom?: KicadBomLine[];
  manifest_checks?: ManifestCheckResult[];
}

export interface LoadedAssembly {
  assembly: Assembly;
  dir: string;
  step_docs: Record<string, string>;
}

export interface LoadedWorkspace {
  root: string;
  parts: Map<string, LoadedPart>;
  assemblies: Map<string, LoadedAssembly>;
  orders: Order[];
  decisions: DecisionRecord[];
  load_errors: Array<{ file: string; message: string }>;
}

function parseFrontmatter(raw: string): { meta: Record<string, string | string[]>; body: string } {
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/);
  if (!match) return { meta: {}, body: raw };
  const meta: Record<string, string | string[]> = {};
  for (const line of match[1].split(/\r?\n/)) {
    const idx = line.indexOf(":");
    if (idx === -1) continue;
    const key = line.slice(0, idx).trim();
    const val = line.slice(idx + 1).trim();
    if (val.startsWith("[") && val.endsWith("]")) {
      meta[key] = val
        .slice(1, -1)
        .split(",")
        .map((s) => s.trim().replace(/^["']|["']$/g, ""))
        .filter(Boolean);
    } else {
      meta[key] = val.replace(/^["']|["']$/g, "");
    }
  }
  return { meta, body: match[2].trim() };
}

export function loadWorkspace(plmRoot: string): LoadedWorkspace {
  const parts = new Map<string, LoadedPart>();
  const assemblies = new Map<string, LoadedAssembly>();
  const load_errors: Array<{ file: string; message: string }> = [];
  let orders: Order[] = [];
  const decisions: DecisionRecord[] = [];

  // 1. Load parts/*/part.json + free-form *.md
  const partsDir = path.join(plmRoot, "parts");
  if (fs.existsSync(partsDir)) {
    for (const entry of fs.readdirSync(partsDir, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      const dir = path.join(partsDir, entry.name);
      const partFile = path.join(dir, "part.json");
      if (!fs.existsSync(partFile)) {
        load_errors.push({ file: path.relative(plmRoot, dir), message: "Part directory missing part.json" });
        continue;
      }

      try {
        const raw = JSON.parse(fs.readFileSync(partFile, "utf8"));
        const parsed = parsePart(raw);

        if (parsed.id !== entry.name) {
          load_errors.push({
            file: path.relative(plmRoot, partFile),
            message: `Part id "${parsed.id}" does not match folder name "${entry.name}"`,
          });
        }

        // Collect all free-form *.md files & extra attachments (PDFs, images, etc.)
        const markdown_files: Array<{ name: string; content: string }> = [];
        const extra_files: string[] = [];
        for (const f of fs.readdirSync(dir)) {
          if (f === "part.json") continue;
          const full = path.join(dir, f);
          if (!fs.statSync(full).isFile()) continue;
          if (f.endsWith(".md")) {
            markdown_files.push({ name: f, content: fs.readFileSync(full, "utf8") });
          } else {
            extra_files.push(f);
          }
        }
        markdown_files.sort((a, b) => (a.name === "notes.md" ? -1 : b.name === "notes.md" ? 1 : a.name.localeCompare(b.name)));

        // Inspect STL if present
        let stl_meta: StlMetadata | undefined;
        if (parsed.model?.type === "stl") {
          const stlAbs = path.resolve(dir, parsed.model.path);
          if (fs.existsSync(stlAbs)) {
            stl_meta = inspectStl(stlAbs);
          } else {
            load_errors.push({
              file: path.relative(plmRoot, partFile),
              message: `STL model file not found: ${parsed.model.path}`,
            });
          }
        }

        // Ingest KiCad BOM + verify release-manifest.json if kicad_pcba
        let kicad_bom: KicadBomLine[] | undefined;
        let manifest_checks: ManifestCheckResult[] | undefined;
        if (parsed.producer?.type === "kicad_pcba") {
          if (parsed.producer.bom_csv) {
            const bomAbs = path.resolve(dir, parsed.producer.bom_csv);
            if (fs.existsSync(bomAbs)) {
              kicad_bom = parseKicadBomCsv(bomAbs, parsed.producer.designator_regex);
            } else {
              load_errors.push({
                file: path.relative(plmRoot, partFile),
                message: `KiCad BOM CSV not found: ${parsed.producer.bom_csv}`,
              });
            }
          }
          if (parsed.producer.manifest_json) {
            const manAbs = path.resolve(dir, parsed.producer.manifest_json);
            if (fs.existsSync(manAbs)) {
              manifest_checks = verifyReleaseManifest(manAbs);
            } else {
              load_errors.push({
                file: path.relative(plmRoot, partFile),
                message: `Release manifest not found: ${parsed.producer.manifest_json}`,
              });
            }
          }
        }

        parts.set(parsed.id, {
          part: parsed,
          dir,
          rel_dir: path.relative(plmRoot, dir),
          markdown_files,
          extra_files,
          stl_meta,
          kicad_bom,
          manifest_checks,
        });
      } catch (err) {
        load_errors.push({
          file: path.relative(plmRoot, partFile),
          message: err instanceof Error ? err.message : String(err),
        });
      }
    }
  }

  // 2. Load assemblies/*/assembly.json (supports "extends" inheritance!) + optional step .md docs
  const asmDir = path.join(plmRoot, "assemblies");
  if (fs.existsSync(asmDir)) {
    const rawAsms = new Map<string, { raw: Record<string, unknown>; dir: string; file: string }>();
    for (const entry of fs.readdirSync(asmDir, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      const dir = path.join(asmDir, entry.name);
      const asmFile = path.join(dir, "assembly.json");
      if (!fs.existsSync(asmFile)) continue;
      try {
        const raw = JSON.parse(fs.readFileSync(asmFile, "utf8")) as Record<string, unknown>;
        // Allow optional modular sibling files (harnesses.json, stackups.json) to keep assembly.json lean
        const harFile = path.join(dir, "harnesses.json");
        if (raw.harnesses === undefined && fs.existsSync(harFile)) {
          raw.harnesses = JSON.parse(fs.readFileSync(harFile, "utf8"));
        }
        const stFile = path.join(dir, "stackups.json");
        if (raw.stackups === undefined && fs.existsSync(stFile)) {
          raw.stackups = JSON.parse(fs.readFileSync(stFile, "utf8"));
        }
        rawAsms.set(String(raw.id ?? entry.name), { raw, dir, file: asmFile });
      } catch (err) {
        load_errors.push({ file: path.relative(plmRoot, asmFile), message: err instanceof Error ? err.message : String(err) });
      }
    }

    const resolveRaw = (id: string, depth = 0): { resolved: Record<string, unknown>; baseDirs: string[] } | null => {
      if (depth > 5) throw new Error(`Circular assembly extends detected at "${id}"`);
      const entry = rawAsms.get(id);
      if (!entry) return null;
      const raw = entry.raw;
      if (typeof raw.extends !== "string") {
        return { resolved: structuredClone(raw), baseDirs: [entry.dir] };
      }
      const parent = resolveRaw(raw.extends, depth + 1);
      if (!parent) throw new Error(`Assembly "${id}" extends unknown assembly "${raw.extends}"`);

      const merged = structuredClone(parent.resolved);
      merged.id = raw.id;
      // Clearance volumes depend on a particular revision's mechanical datums.
      merged.clearance_audit = raw.clearance_audit;
      merged.name = raw.name ?? merged.name;
      merged.rev = raw.rev ?? merged.rev;
      merged.status = raw.status ?? merged.status;
      merged.description = raw.description ?? merged.description;
      if (raw.fx_rates) merged.fx_rates = raw.fx_rates;

      const replaceParts = (raw.replace_parts ?? {}) as Record<string, string>;
      const omitInstances = new Set(Array.isArray(raw.omit_instances) ? (raw.omit_instances as string[]) : []);
      const omitHarnesses = new Set(Array.isArray(raw.omit_harnesses) ? (raw.omit_harnesses as string[]) : []);
      const omitStackups = new Set(Array.isArray(raw.omit_stackups) ? (raw.omit_stackups as string[]) : []);

      // Apply part replacements & omitted instances across steps
      const steps = (merged.steps as Array<Record<string, unknown>>) ?? [];
      merged.steps = steps
        .map((s) => {
          const insts = ((s.instances as Array<Record<string, unknown>>) ?? [])
            .filter((inst) => !omitInstances.has(String(inst.instance_id)))
            .map((inst) => {
              const pid = String(inst.part_id);
              if (replaceParts[pid]) inst.part_id = replaceParts[pid];
              if (inst.bonding && typeof inst.bonding === "object") {
                const b = inst.bonding as Record<string, string>;
                if (b.sticks_to && replaceParts[b.sticks_to]) b.sticks_to = replaceParts[b.sticks_to];
                if (b.bonds_to && replaceParts[b.bonds_to]) b.bonds_to = replaceParts[b.bonds_to];
                if (b.presses_against && replaceParts[b.presses_against]) b.presses_against = replaceParts[b.presses_against];
              }
              return inst;
            });
          return { ...s, instances: insts };
        })
        .filter((s) => (s.instances as unknown[]).length > 0)
        .map((s, idx) => ({ ...s, step: idx + 1 }));

      if (Array.isArray(merged.harnesses)) {
        merged.harnesses = (merged.harnesses as Array<Record<string, unknown>>)
          .filter((h) => !omitHarnesses.has(String(h.id)))
          .map((h) => {
            if (typeof h.part_id === "string" && replaceParts[h.part_id]) h.part_id = replaceParts[h.part_id];
            return h;
          });
      }

      if (Array.isArray(merged.stackups)) {
        merged.stackups = (merged.stackups as Array<Record<string, unknown>>)
          .filter((st) => !omitStackups.has(String(st.id)))
          .map((st) => {
            if (Array.isArray(st.between)) {
              st.between = (st.between as string[]).map((p) => replaceParts[p] ?? p);
            }
            return st;
          });
      }

      return { resolved: merged, baseDirs: [entry.dir, ...parent.baseDirs] };
    };

    for (const [id, entry] of rawAsms) {
      try {
        const res = resolveRaw(id);
        if (!res) continue;
        const parsed = parseAssembly(res.resolved);

        // Single-source CAD transforms & stackup gaps sync from cad/exports/<rev>/transforms.json.
        // Keyed by instance_id (not part_id), and only populates transforms when omitted in assembly.json
        // so any other assembly can freely override placement without conflict.
        const repoRoot = plmRoot;
        const tfCandidates = [
          path.join(repoRoot, "cad", "exports", parsed.rev, "transforms.json"),
          ...(typeof entry.raw.extends === "string"
            ? [path.join(repoRoot, "cad", "exports", "V13", "transforms.json")]
            : []),
        ];
        for (const tfPath of tfCandidates) {
          if (fs.existsSync(tfPath)) {
            try {
              const tfData = JSON.parse(fs.readFileSync(tfPath, "utf8")) as {
                instances?: Record<string, { position: [number, number, number]; rotation: [number, number, number] }>;
                gaps?: Record<string, number>;
              };
              if (tfData.instances && typeof tfData.instances === "object") {
                for (const s of parsed.steps) {
                  for (const inst of s.instances) {
                    if (inst.transform) continue; // explicit assembly-level transform wins
                    const cadTf = tfData.instances[inst.instance_id];
                    if (cadTf && Array.isArray(cadTf.position) && Array.isArray(cadTf.rotation)) {
                      inst.transform = {
                        position: [Number(cadTf.position[0]), Number(cadTf.position[1]), Number(cadTf.position[2])],
                        rotation: [Number(cadTf.rotation[0]), Number(cadTf.rotation[1]), Number(cadTf.rotation[2])],
                      };
                    }
                  }
                }
              }
              if (tfData.gaps && typeof tfData.gaps === "object") {
                for (const st of parsed.stackups) {
                  if (typeof tfData.gaps[st.id] === "number") {
                    st.available_gap_mm = tfData.gaps[st.id];
                  }
                }
              }
              break;
            } catch (err) {
              load_errors.push({
                file: path.relative(plmRoot, tfPath),
                message: `Failed to parse CAD transforms.json: ${err instanceof Error ? err.message : String(err)}`,
              });
            }
          }
        }

        const step_docs: Record<string, string> = {};
        for (const s of parsed.steps) {
          if (s.doc) {
            let found = false;
            for (const d of res.baseDirs) {
              const docAbs = path.resolve(d, s.doc);
              if (fs.existsSync(docAbs)) {
                step_docs[s.id] = fs.readFileSync(docAbs, "utf8");
                found = true;
                break;
              }
            }
            if (!found) {
              load_errors.push({
                file: path.relative(plmRoot, entry.file),
                message: `Step "${s.id}" doc not found: ${s.doc}`,
              });
            }
          }
        }
        assemblies.set(parsed.id, { assembly: parsed, dir: entry.dir, step_docs });
      } catch (err) {
        load_errors.push({
          file: path.relative(plmRoot, entry.file),
          message: err instanceof Error ? err.message : String(err),
        });
      }
    }
  }

  // 3. Load orders.json (optional)
  const ordersPath = path.join(plmRoot, "orders.json");
  if (fs.existsSync(ordersPath)) {
    try {
      const raw = JSON.parse(fs.readFileSync(ordersPath, "utf8"));
      orders = parseOrdersFile(raw);
    } catch (err) {
      load_errors.push({
        file: "orders.json",
        message: err instanceof Error ? err.message : String(err),
      });
    }
  }

  // 4. Load decisions/*.md (ADRs)
  const decDir = path.join(plmRoot, "decisions");
  if (fs.existsSync(decDir)) {
    for (const f of fs.readdirSync(decDir).sort()) {
      if (!f.endsWith(".md")) continue;
      const full = path.join(decDir, f);
      const raw = fs.readFileSync(full, "utf8");
      const { meta, body } = parseFrontmatter(raw);
      decisions.push({
        id: String(meta.id ?? f.replace(/\.md$/, "")),
        title: String(meta.title ?? f.replace(/\.md$/, "")),
        date: String(meta.date ?? ""),
        status: String(meta.status ?? "accepted"),
        parts: Array.isArray(meta.parts) ? meta.parts : [],
        file: path.relative(plmRoot, full),
        body_md: body,
      });
    }
  }

  return { root: plmRoot, parts, assemblies, orders, decisions, load_errors };
}
