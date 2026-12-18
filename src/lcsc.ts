import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import type { LoadedWorkspace } from "./loader.ts";

export interface LcscPriceTier {
  qty: number;
  usd: number;
}

export interface LcscPartInfo {
  lcsc: string;
  mpn: string;
  qty_per_panel: number;
  tier: "Basic" | "Extended" | "Unknown";
  footprint: string;
  designators: string[];
  manufacturer?: string;
  datasheet_url?: string;
  stock?: number | null;
  price_tiers_usd: LcscPriceTier[];
  risk: "ok" | "verify_stock" | "low_stock" | "out_of_stock";
  risk_note?: string;
  source: "live_cache" | "sourcing_lock";
}

export interface LcscSourcingSummary {
  updated_at?: string;
  unique_parts: number;
  total_placements: number;
  basic_parts: number;
  extended_parts: number;
  extended_feeder_fee_usd: number;
  flagged_risk_count: number;
  smt_bom_usd_by_batch: Record<number, { components_usd: number; feeder_fee_per_unit_usd: number; total_per_unit_usd: number }>;
  parts: LcscPartInfo[];
}

// Known unverified/low-stock parts flagged in AGENTS.md until live-verified at JLCPCB
const KNOWN_VERIFY_STOCK = new Set(["C22939", "C50543", "C86617"]);

function parseCsvLine(line: string): string[] {
  const res: string[] = [];
  let cur = "";
  let inQ = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQ && line[i + 1] === '"') { cur += '"'; i++; }
      else inQ = !inQ;
    } else if (ch === "," && !inQ) {
      res.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  res.push(cur.trim());
  return res;
}

interface CacheEntry {
  lcsc: string;
  mpn?: string;
  manufacturer?: string;
  tier?: "Basic" | "Extended";
  stock?: number;
  datasheet_url?: string;
  price_tiers_usd?: LcscPriceTier[];
  fetched_at: string;
}

export async function refreshLcscCache(plmRoot: string, lcscCodes: string[]): Promise<{ ok: number; failed: number; cachePath: string }> {
  const cacheDir = path.join(plmRoot, "cache");
  fs.mkdirSync(cacheDir, { recursive: true });
  const cachePath = path.join(cacheDir, "lcsc-cache.json");
  const existing: Record<string, CacheEntry> = fs.existsSync(cachePath)
    ? JSON.parse(fs.readFileSync(cachePath, "utf8"))
    : {};

  let ok = 0;
  let failed = 0;

  for (const code of lcscCodes) {
    try {
      const url = `https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail?componentCode=${encodeURIComponent(code)}`;
      const raw = execFileSync("curl", ["-sS", "--max-time", "8", "-A", "Mozilla/5.0", url], { encoding: "utf8" });
      const json = JSON.parse(raw) as { data?: Record<string, unknown> };
      const d = json?.data;
      if (!d) { failed++; continue; }

      const pricesRaw = Array.isArray(d.prices)
        ? (d.prices as Array<Record<string, unknown>>)
        : Array.isArray(d.componentPrices)
        ? (d.componentPrices as Array<Record<string, unknown>>)
        : [];
      const tiers: LcscPriceTier[] = pricesRaw
        .map((p) => ({ qty: Number(p.startNumber ?? 1), usd: Number(p.productPrice ?? 0) }))
        .filter((t) => Number.isFinite(t.qty) && Number.isFinite(t.usd) && t.usd > 0)
        .sort((a, b) => a.qty - b.qty);

      existing[code] = {
        lcsc: code,
        mpn: typeof d.componentModelEn === "string" ? d.componentModelEn : undefined,
        manufacturer: typeof d.componentBrandEn === "string" ? d.componentBrandEn : undefined,
        tier: d.componentLibraryType === "base" ? "Basic" : "Extended",
        stock: typeof d.stockCount === "number" ? d.stockCount : undefined,
        datasheet_url: typeof d.dataManualUrl === "string" ? d.dataManualUrl : undefined,
        price_tiers_usd: tiers,
        fetched_at: new Date().toISOString(),
      };
      ok++;
    } catch {
      failed++;
    }
  }

  fs.writeFileSync(cachePath, JSON.stringify(existing, null, 2) + "\n");
  return { ok, failed, cachePath };
}

function unitUsdAtQty(tiers: LcscPriceTier[], totalQty: number): number {
  if (!tiers.length) return 0;
  let chosen = tiers[0];
  for (const t of tiers) {
    if (t.qty <= totalQty) chosen = t;
  }
  return chosen.usd;
}

export function buildLcscSourcing(ws: LoadedWorkspace): LcscSourcingSummary {
  const cachePath = path.join(ws.root, "cache", "lcsc-cache.json");
  const cache: Record<string, CacheEntry> = fs.existsSync(cachePath)
    ? JSON.parse(fs.readFileSync(cachePath, "utf8"))
    : {};

  // Locate sourcing-lock.csv alongside any kicad_pcba manifest
  const lockMap = new Map<string, { mpn: string; tier: "Basic" | "Extended"; qty: number; footprint: string; designators: string[] }>();
  for (const lp of ws.parts.values()) {
    if (lp.part.producer?.type === "kicad_pcba" && lp.part.producer.bom_csv) {
      const lockPath = path.resolve(lp.dir, path.dirname(lp.part.producer.bom_csv), "sourcing-lock.csv");
      if (fs.existsSync(lockPath)) {
        const lines = fs.readFileSync(lockPath, "utf8").split(/\r?\n/).filter((l) => l.trim());
        for (let i = 1; i < lines.length; i++) {
          const cols = parseCsvLine(lines[i]);
          if (cols.length < 6) continue;
          const [lcsc, mpn, qtyStr, tierStr, footprint, desStr] = cols;
          lockMap.set(lcsc, {
            mpn,
            qty: Number(qtyStr) || 0,
            tier: tierStr === "Basic" ? "Basic" : "Extended",
            footprint,
            designators: desStr.split(",").map((s) => s.trim()).filter(Boolean),
          });
        }
        break;
      }
    }
  }

  // Merge all KiCad sub-BOM lines across all PCBAs
  const agg = new Map<string, { comment: string; footprint: string; designators: Set<string> }>();
  for (const lp of ws.parts.values()) {
    for (const line of lp.kicad_bom ?? []) {
      const cur = agg.get(line.lcsc) ?? { comment: line.comment, footprint: line.footprint, designators: new Set<string>() };
      for (const d of line.designators) cur.designators.add(d);
      agg.set(line.lcsc, cur);
    }
  }

  const parts: LcscPartInfo[] = [];
  let latestFetch: string | undefined;

  for (const [lcsc, info] of agg) {
    const lock = lockMap.get(lcsc);
    const cached = cache[lcsc];
    if (cached?.fetched_at && (!latestFetch || cached.fetched_at > latestFetch)) {
      latestFetch = cached.fetched_at;
    }

    const tier = cached?.tier ?? lock?.tier ?? "Unknown";
    const stock = cached?.stock ?? null;
    const tiers = cached?.price_tiers_usd ?? [];

    let risk: LcscPartInfo["risk"] = "ok";
    let riskNote: string | undefined;
    if (stock !== null) {
      if (stock === 0) { risk = "out_of_stock"; riskNote = "0 in JLCPCB SMT stock"; }
      else if (stock < 500) { risk = "low_stock"; riskNote = `Low stock (${stock} pcs)`; }
    } else if (KNOWN_VERIFY_STOCK.has(lcsc)) {
      risk = "verify_stock";
      riskNote = "Flagged in AGENTS.md — verify live JLCPCB SMT stock before ordering";
    }

    parts.push({
      lcsc,
      mpn: cached?.mpn ?? lock?.mpn ?? info.comment,
      qty_per_panel: info.designators.size,
      tier,
      footprint: info.footprint,
      designators: [...info.designators].sort(),
      manufacturer: cached?.manufacturer,
      datasheet_url: cached?.datasheet_url,
      stock,
      price_tiers_usd: tiers,
      risk,
      risk_note: riskNote,
      source: cached ? "live_cache" : "sourcing_lock",
    });
  }

  parts.sort((a, b) => (a.risk !== "ok" ? -1 : b.risk !== "ok" ? 1 : a.tier.localeCompare(b.tier) || a.lcsc.localeCompare(b.lcsc)));

  const basicParts = parts.filter((p) => p.tier === "Basic").length;
  const extendedParts = parts.filter((p) => p.tier === "Extended").length;
  const feederFeeTotal = extendedParts * 3.0; // JLCPCB $3 per unique Extended part

  const smtByBatch: LcscSourcingSummary["smt_bom_usd_by_batch"] = {};
  for (const bq of [1, 10, 50, 100, 500, 1000]) {
    let compUsd = 0;
    for (const p of parts) {
      compUsd += unitUsdAtQty(p.price_tiers_usd, p.qty_per_panel * bq) * p.qty_per_panel;
    }
    const feePerUnit = feederFeeTotal / bq;
    smtByBatch[bq] = {
      components_usd: Math.round(compUsd * 100) / 100,
      feeder_fee_per_unit_usd: Math.round(feePerUnit * 100) / 100,
      total_per_unit_usd: Math.round((compUsd + feePerUnit) * 100) / 100,
    };
  }

  return {
    updated_at: latestFetch,
    unique_parts: parts.length,
    total_placements: parts.reduce((a, b) => a + b.qty_per_panel, 0),
    basic_parts: basicParts,
    extended_parts: extendedParts,
    extended_feeder_fee_usd: feederFeeTotal,
    flagged_risk_count: parts.filter((p) => p.risk !== "ok").length,
    smt_bom_usd_by_batch: smtByBatch,
    parts,
  };
}
