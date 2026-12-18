import type { Currency, QuoteConfidence, SupplierQuote } from "./schema.ts";

export interface FxRates {
  CNY_TO_EUR: number;
  USD_TO_EUR: number;
}

export interface SelectedQuote {
  vendor: string;
  currency: Currency;
  unit_native: number;
  unit_eur: number;
  tier_qty: number;
  confidence?: QuoteConfidence;
  link?: string;
  sku?: string;
  search_query?: string;
  lead_time_days?: number;
}

export function toEur(amount: number, currency: Currency, fx: FxRates): number {
  if (currency === "EUR") return amount;
  if (currency === "CNY") return amount * fx.CNY_TO_EUR;
  return amount * fx.USD_TO_EUR;
}

export function selectBestQuote(
  quotes: SupplierQuote[],
  totalOrderQty: number,
  fx: FxRates
): SelectedQuote | null {
  if (!quotes || quotes.length === 0) return null;

  // Exclude dev/prototype-only quotes from production COGS when production quotes exist
  const prodQuotes = quotes.filter((q) => q.role !== "dev_proto");
  const basePool = prodQuotes.length > 0 ? prodQuotes : quotes;

  // Respect MOQ when at least one vendor meets totalOrderQty; otherwise fall back to full pool
  const moqEligible = basePool.filter((q) => q.moq === undefined || q.moq <= totalOrderQty);
  const pool = moqEligible.length > 0 ? moqEligible : basePool;

  let best: SelectedQuote | null = null;

  for (const q of pool) {
    const sortedTiers = [...q.tiers].sort((a, b) => a.qty - b.qty);
    let chosen = sortedTiers[0];
    for (const t of sortedTiers) {
      if (t.qty <= totalOrderQty) {
        chosen = t;
      }
    }
    const unitEur = toEur(chosen.unit, q.currency, fx);
    const candidate: SelectedQuote = {
      vendor: q.vendor,
      currency: q.currency,
      unit_native: chosen.unit,
      unit_eur: unitEur,
      tier_qty: chosen.qty,
      confidence: q.confidence,
      link: q.link,
      sku: q.sku,
      search_query: q.search_query,
      lead_time_days: q.lead_time_days,
    };

    if (!best || candidate.unit_eur < best.unit_eur) {
      best = candidate;
    }
  }

  return best;
}
