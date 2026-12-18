import { PLM_ROOT } from "./workspace.ts";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { loadWorkspace } from "./loader.ts";
import { buildBundle } from "./builder.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DIST_DIR = path.join(PLM_ROOT, "dist");
const UI_DIR = path.resolve(__dirname, "..", "ui");
const PORT = Number(process.env.PORT ?? "4173");

const MIME: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".stl": "application/octet-stream",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".pdf": "application/pdf",
};

// Always build fresh on startup
let cachedBundle = buildBundle(loadWorkspace(PLM_ROOT), DIST_DIR);

// SSE live-reload clients
const sseClients = new Set<http.ServerResponse>();
function broadcastReload(type: "bundle" | "ui") {
  const payload = `data: ${JSON.stringify({ type, ts: Date.now() })}\n\n`;
  for (const client of sseClients) {
    try {
      client.write(payload);
    } catch {
      sseClients.delete(client);
    }
  }
}

function rebuildFreshSubprocess() {
  const cliPath = path.join(__dirname, "cli.ts");
  const r = spawnSync(process.execPath, [cliPath, "build"], { cwd: PLM_ROOT, env: { ...process.env, PLM_ROOT }, encoding: "utf8" });
  if (r.status !== 0) {
    throw new Error(r.stderr || r.stdout || `Rebuild exited with code ${r.status}`);
  }
  const bundleFile = path.join(DIST_DIR, "product.bundle.json");
  cachedBundle = JSON.parse(fs.readFileSync(bundleFile, "utf8"));
  return cachedBundle;
}

// Auto-rebuild & hot-reload browser when parts/, assemblies/, decisions/, orders.json, or ui/ change
let rebuildTimer: ReturnType<typeof setTimeout> | null = null;
function scheduleWatchAction(kind: "bundle" | "ui") {
  if (rebuildTimer) clearTimeout(rebuildTimer);
  rebuildTimer = setTimeout(() => {
    rebuildTimer = null;
    if (kind === "bundle") {
      try {
        rebuildFreshSubprocess();
        console.log(`[watch] Rebuilt PLM bundle -> reloading ${sseClients.size} client(s)`);
        broadcastReload("bundle");
      } catch (err) {
        console.error(`[watch] Rebuild failed:`, err instanceof Error ? err.message : err);
      }
    } else {
      console.log(`[watch] UI changed -> reloading ${sseClients.size} client(s)`);
      broadcastReload("ui");
    }
  }, 250);
}

for (const rel of ["parts", "assemblies", "decisions", "orders.json"]) {
  const target = path.join(PLM_ROOT, rel);
  if (fs.existsSync(target)) {
    try {
      fs.watch(target, { recursive: true }, (_ev, fname) => {
        if (fname && String(fname).includes(".DS_Store")) return;
        scheduleWatchAction("bundle");
      });
    } catch {
      // ignore unsupported watch targets
    }
  }
}
if (fs.existsSync(UI_DIR)) {
  try {
    fs.watch(UI_DIR, { recursive: true }, (_ev, fname) => {
      if (fname && String(fname).includes(".DS_Store")) return;
      scheduleWatchAction("ui");
    });
  } catch {
    // ignore
  }
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url ?? "/", `http://localhost:${PORT}`);
  const pathname = decodeURIComponent(url.pathname);

  // SSE: GET /api/events — live hot-reload stream
  if (pathname === "/api/events" && req.method === "GET") {
    res.writeHead(200, {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-store",
      Connection: "keep-alive",
    });
    res.write(`data: ${JSON.stringify({ type: "connected", ts: Date.now() })}\n\n`);
    sseClients.add(res);
    req.on("close", () => sseClients.delete(res));
    return;
  }

  // API: GET /api/bundle — always serve fresh dist/product.bundle.json if rebuilt on disk
  if (pathname === "/api/bundle" && req.method === "GET") {
    const bundleFile = path.join(DIST_DIR, "product.bundle.json");
    res.writeHead(200, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
    if (fs.existsSync(bundleFile)) {
      fs.createReadStream(bundleFile).pipe(res);
    } else {
      res.end(JSON.stringify(cachedBundle));
    }
    return;
  }

  // API: POST /api/rebuild — spawn fresh cli.ts build so edits to src/*.ts are always picked up
  if (pathname === "/api/rebuild" && req.method === "POST") {
    try {
      const b = rebuildFreshSubprocess();
      broadcastReload("bundle");
      res.writeHead(200, { "Content-Type": "application/json; charset=utf-8" });
      res.end(JSON.stringify({ ok: true, bundle: b }));
    } catch (err) {
      res.writeHead(500, { "Content-Type": "application/json; charset=utf-8" });
      res.end(JSON.stringify({ ok: false, error: err instanceof Error ? err.message : String(err) }));
    }
    return;
  }

  // Downloadable fab / print / STEP files resolved from part.producer
  if (pathname.startsWith("/fab/")) {
    const [, , partId, fileKey] = pathname.split("/");
    const parts = cachedBundle.parts as Record<string, { rel_dir?: string; fab_files?: Array<{ key: string; filename: string; rel_path: string }> }>;
    const part = parts[partId];
    const entry = part?.fab_files?.find((f) => f.key === fileKey);
    if (part?.rel_dir && entry) {
      const abs = path.resolve(PLM_ROOT, part.rel_dir, entry.rel_path);
      if (fs.existsSync(abs) && fs.statSync(abs).isFile()) {
        res.writeHead(200, {
          "Content-Type": "application/octet-stream",
          "Content-Disposition": `attachment; filename="${entry.filename}"`,
        });
        fs.createReadStream(abs).pipe(res);
        return;
      }
    }
    res.writeHead(404);
    res.end("Fab file not found");
    return;
  }

  // Static STL assets from dist/assets/
  if (pathname.startsWith("/assets/")) {
    const file = path.basename(pathname);
    const abs = path.join(DIST_DIR, "assets", file);
    if (fs.existsSync(abs) && fs.statSync(abs).isFile()) {
      res.writeHead(200, { "Content-Type": "application/octet-stream" });
      fs.createReadStream(abs).pipe(res);
      return;
    }
    res.writeHead(404);
    res.end("Asset not found");
    return;
  }

  // UI static files
  const rel = pathname === "/" ? "index.html" : pathname.replace(/^\/+/, "");
  const uiPath = path.resolve(UI_DIR, rel);
  if (!uiPath.startsWith(UI_DIR) || !fs.existsSync(uiPath) || !fs.statSync(uiPath).isFile()) {
    res.writeHead(404);
    res.end("Not found");
    return;
  }
  const ext = path.extname(uiPath).toLowerCase();
  res.writeHead(200, { "Content-Type": MIME[ext] ?? "application/octet-stream", "Cache-Control": "no-store" });
  fs.createReadStream(uiPath).pipe(res);
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`Piaf PLM Explorer running at http://127.0.0.1:${PORT} (auto-watch + SSE hot reload active)`);
  console.log(`  Parts: ${Object.keys(cachedBundle.parts).length} | Validation: ${cachedBundle.validation.ok ? "PASS" : "FAIL"} (${cachedBundle.validation.errors} err, ${cachedBundle.validation.warnings} warn)`);
});
