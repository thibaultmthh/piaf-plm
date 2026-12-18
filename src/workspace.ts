import path from "node:path";

export const PLM_ROOT = path.resolve(
  process.env.PLM_ROOT || path.join(import.meta.dirname, "..", "examples", "piaf")
);
