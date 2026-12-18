import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";

export interface KicadBomLine {
  comment: string;
  designators: string[];
  qty: number;
  footprint: string;
  lcsc: string;
}

export interface ManifestCheckResult {
  file: string;
  expected_sha256: string;
  actual_sha256: string | null;
  ok: boolean;
  reason?: string;
}

function parseCsvLine(line: string): string[] {
  const result: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      result.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  result.push(cur.trim());
  return result;
}

export function parseKicadBomCsv(csvAbsPath: string, designatorRegex?: string): KicadBomLine[] {
  const raw = fs.readFileSync(csvAbsPath, "utf8");
  const lines = raw.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length < 2) return [];

  const regex = designatorRegex ? new RegExp(designatorRegex) : null;
  const out: KicadBomLine[] = [];

  for (let i = 1; i < lines.length; i++) {
    const cols = parseCsvLine(lines[i]);
    if (cols.length < 4) continue;
    const [comment, designatorStr, footprint, lcsc] = cols;
    const allDesignators = designatorStr
      .split(",")
      .map((d) => d.trim())
      .filter(Boolean);

    const filtered = regex ? allDesignators.filter((d) => regex.test(d)) : allDesignators;
    if (filtered.length === 0) continue;

    out.push({
      comment,
      designators: filtered,
      qty: filtered.length,
      footprint,
      lcsc,
    });
  }

  return out;
}

export function verifyReleaseManifest(manifestAbsPath: string): ManifestCheckResult[] {
  const dir = path.dirname(manifestAbsPath);
  const raw = JSON.parse(fs.readFileSync(manifestAbsPath, "utf8")) as Record<string, unknown>;
  const results: ManifestCheckResult[] = [];

  const artifacts = (raw.artifacts ?? raw.files ?? raw.sha256) as
    | Record<string, unknown>
    | Array<Record<string, unknown>>
    | undefined;

  if (!artifacts) return results;

  const entries: Array<{ file: string; sha256: string }> = [];

  if (Array.isArray(artifacts)) {
    for (const item of artifacts) {
      const f = String(item.file ?? item.path ?? item.name ?? "");
      const s = String(item.sha256 ?? item.hash ?? "");
      if (f && s) entries.push({ file: f, sha256: s });
    }
  } else if (typeof artifacts === "object") {
    for (const [k, v] of Object.entries(artifacts)) {
      if (typeof v === "string") {
        entries.push({ file: k, sha256: v });
      } else if (v && typeof v === "object") {
        const obj = v as Record<string, unknown>;
        const f = String(obj.file ?? obj.path ?? k);
        const s = String(obj.sha256 ?? obj.hash ?? "");
        if (f && s) entries.push({ file: f, sha256: s });
      }
    }
  }

  for (const entry of entries) {
    const targetPath = path.resolve(dir, entry.file);
    if (!fs.existsSync(targetPath)) {
      results.push({
        file: entry.file,
        expected_sha256: entry.sha256,
        actual_sha256: null,
        ok: false,
        reason: "File missing on disk",
      });
      continue;
    }
    const actual = crypto.createHash("sha256").update(fs.readFileSync(targetPath)).digest("hex");
    const ok = actual.toLowerCase() === entry.sha256.toLowerCase();
    results.push({
      file: entry.file,
      expected_sha256: entry.sha256,
      actual_sha256: actual,
      ok,
      reason: ok ? undefined : "SHA-256 mismatch (file edited without regenerating release manifest)",
    });
  }

  return results;
}
