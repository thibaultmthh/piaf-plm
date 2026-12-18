import type { EvaluatedHarness } from "./harness.ts";
import type { LoadedWorkspace } from "./loader.ts";

function esc(s: string): string {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Generates a deterministic, zero-drift 2D System Block & Harness Wiring Schematic (SVG)
 * directly from the validated product graph (parts connectors + evaluated harnesses).
 */
export function generateWiringSvg(
  ws: LoadedWorkspace,
  assemblyName: string,
  assemblyRev: string,
  harnesses: EvaluatedHarness[]
): string {
  // Identify hub part (the part with the most harness endpoints — typically the motherboard)
  const degree = new Map<string, number>();
  for (const h of harnesses) {
    degree.set(h.from.part_id, (degree.get(h.from.part_id) ?? 0) + 1);
    degree.set(h.to.part_id, (degree.get(h.to.part_id) ?? 0) + 1);
  }
  const sortedParts = [...degree.entries()].sort((a, b) => b[1] - a[1]);
  const hubId = sortedParts[0]?.[0] ?? "pcba_motherboard";
  const peripherals = sortedParts.slice(1).map(([id]) => id);

  // Split peripherals evenly into left and right columns
  const leftIds: string[] = [];
  const rightIds: string[] = [];
  peripherals.forEach((pid, idx) => {
    if (idx % 2 === 0) leftIds.push(pid);
    else rightIds.push(pid);
  });

  const W = 1320;
  const colLeftX = 28;
  const cardW = 280;
  const hubX = 490;
  const hubW = 340;
  const colRightX = 1012;
  const topY = 82;
  const cardGap = 24;

  interface PortPos { x: number; y: number; side: "left" | "right" }
  const portCoords = new Map<string, PortPos>(); // `${partId}.${connId}` -> PortPos
  const svgParts: string[] = [];

  // Helper to render a peripheral card
  function drawPeripheralColumn(ids: string[], x: number, portSide: "left" | "right"): number {
    let y = topY;
    for (const pid of ids) {
      const lp = ws.parts.get(pid);
      const p = lp?.part;
      const conns = p?.connectors ?? [];
      const h = Math.max(88, 52 + conns.length * 36);

      svgParts.push(`
        <g class="wiring-node" data-part-id="${esc(pid)}" style="cursor:pointer;">
          <rect x="${x}" y="${y}" width="${cardW}" height="${h}" rx="8" fill="#ffffff" stroke="#c9c9be" stroke-width="1.4" />
          <rect x="${x}" y="${y}" width="${cardW}" height="28" rx="8" fill="#f3f3ef" />
          <rect x="${x}" y="${y + 20}" width="${cardW}" height="8" fill="#f3f3ef" />
          <line x1="${x}" y1="${y + 28}" x2="${x + cardW}" y2="${y + 28}" stroke="#e1e1da" stroke-width="1" />
          <text x="${x + 12}" y="${y + 18}" font-family="ui-monospace, monospace" font-size="11" font-weight="700" fill="#181a1f">${esc(pid)}</text>
          <text x="${x + 12}" y="${y + 44}" font-family="-apple-system, sans-serif" font-size="11" fill="#646873">${esc((p?.name ?? pid).slice(0, 34))}</text>
      `);

      conns.forEach((c, ci) => {
        const py = y + 66 + ci * 32;
        const px = portSide === "right" ? x + cardW : x;
        portCoords.set(`${pid}.${c.id}`, { x: px, y: py, side: portSide });
        const pinSummary = c.pins.length <= 6 ? c.pins.join(" · ") : `${c.pins.length} pins (${c.family})`;
        svgParts.push(`
          <circle cx="${px}" cy="${py}" r="5" fill="#181a1f" stroke="#ffffff" stroke-width="1.5" />
          <text x="${portSide === "right" ? x + cardW - 10 : x + 10}" y="${py - 3}" text-anchor="${portSide === "right" ? "end" : "start"}" font-family="ui-monospace, monospace" font-size="10.5" font-weight="700" fill="#181a1f">${esc(c.id)} <tspan fill="#646873" font-weight="400">(${esc(c.family)})</tspan></text>
          <text x="${portSide === "right" ? x + cardW - 10 : x + 10}" y="${py + 10}" text-anchor="${portSide === "right" ? "end" : "start"}" font-family="ui-monospace, monospace" font-size="9" fill="#646873">${esc(pinSummary.slice(0, 38))}</text>
        `);
      });

      svgParts.push(`</g>`);
      y += h + cardGap;
    }
    return y;
  }

  const leftBottom = drawPeripheralColumn(leftIds, colLeftX, "right");
  const rightBottom = drawPeripheralColumn(rightIds, colRightX, "left");

  // Match each hub connector to its partner's exact Y coordinate -> ZERO wire crossings!
  const hubPart = ws.parts.get(hubId)?.part;
  const hubLeftConns: Array<{ c: NonNullable<typeof hubPart>["connectors"][number]; targetY: number }> = [];
  const hubRightConns: Array<{ c: NonNullable<typeof hubPart>["connectors"][number]; targetY: number }> = [];

  for (const c of hubPart?.connectors ?? []) {
    const connected = harnesses.find(
      (h) => (h.from.part_id === hubId && h.from.connector_id === c.id) || (h.to.part_id === hubId && h.to.connector_id === c.id)
    );
    if (!connected) {
      hubRightConns.push({ c, targetY: 9999 });
      continue;
    }
    const partnerPid = connected.from.part_id === hubId ? connected.to.part_id : connected.from.part_id;
    const partnerCid = connected.from.part_id === hubId ? connected.to.connector_id : connected.from.connector_id;
    const partnerPos = portCoords.get(`${partnerPid}.${partnerCid}`);
    const targetY = partnerPos ? partnerPos.y : 9999;
    if (leftIds.includes(partnerPid)) hubLeftConns.push({ c, targetY });
    else hubRightConns.push({ c, targetY });
  }

  hubLeftConns.sort((a, b) => a.targetY - b.targetY);
  hubRightConns.sort((a, b) => a.targetY - b.targetY);

  const hubH = Math.max(leftBottom - topY - cardGap, rightBottom - topY - cardGap, 360);

  // Draw central Hub block
  svgParts.push(`
    <g class="wiring-node" data-part-id="${esc(hubId)}" style="cursor:pointer;">
      <rect x="${hubX}" y="${topY}" width="${hubW}" height="${hubH}" rx="10" fill="#ffffff" stroke="#181a1f" stroke-width="1.8" />
      <rect x="${hubX}" y="${topY}" width="${hubW}" height="38" rx="10" fill="#181a1f" />
      <rect x="${hubX}" y="${topY + 26}" width="${hubW}" height="12" fill="#181a1f" />
      <text x="${hubX + 16}" y="${topY + 23}" font-family="ui-monospace, monospace" font-size="13" font-weight="700" fill="#ffffff">${esc(hubId)}</text>
      <text x="${hubX + hubW - 14}" y="${topY + 23}" text-anchor="end" font-family="ui-monospace, monospace" font-size="10" fill="#a3a8b5">MAIN HUB</text>
      <text x="${hubX + 16}" y="${topY + 58}" font-family="-apple-system, sans-serif" font-size="11.5" font-weight="600" fill="#646873">${esc((hubPart?.name ?? hubId).slice(0, 44))}</text>
  `);

  const drawHubPorts = (items: typeof hubLeftConns, side: "left" | "right") => {
    let minY = topY + 86;
    items.forEach(({ c, targetY }) => {
      const py = targetY < 9000 ? Math.max(minY, targetY) : minY;
      minY = py + 44;
      const px = side === "left" ? hubX : hubX + hubW;
      portCoords.set(`${hubId}.${c.id}`, { x: px, y: py, side });
      const pinSummary = c.pins.length <= 6 ? c.pins.join(" · ") : `${c.pins.length} pins (${c.family})`;
      svgParts.push(`
        <circle cx="${px}" cy="${py}" r="5.5" fill="#d9532f" stroke="#ffffff" stroke-width="1.5" />
        <text x="${side === "left" ? hubX + 12 : hubX + hubW - 12}" y="${py - 2}" text-anchor="${side === "left" ? "start" : "end"}" font-family="ui-monospace, monospace" font-size="11" font-weight="700" fill="#181a1f">${esc(c.id)} <tspan fill="#646873" font-weight="400">${esc(c.family)}</tspan></text>
        <text x="${side === "left" ? hubX + 12 : hubX + hubW - 12}" y="${py + 11}" text-anchor="${side === "left" ? "start" : "end"}" font-family="ui-monospace, monospace" font-size="9" fill="#646873">${esc(pinSummary.slice(0, 28))}</text>
      `);
    });
  };

  drawHubPorts(hubLeftConns, "left");
  drawHubPorts(hubRightConns, "right");
  svgParts.push(`</g>`);

  // Draw all harnesses as smooth cubic Bézier wires + interactive status pills
  const wireParts: string[] = [];
  for (const h of harnesses) {
    const p1 = portCoords.get(`${h.from.part_id}.${h.from.connector_id}`);
    const p2 = portCoords.get(`${h.to.part_id}.${h.to.connector_id}`);
    if (!p1 || !p2) continue;

    const midX = (p1.x + p2.x) / 2;
    const midY = (p1.y + p2.y) / 2;
    const stroke = h.ok ? h.color : "#c42b2b";
    const dash = h.optional ? ' stroke-dasharray="6,4"' : "";
    const width = h.kind === "ribbon" ? 4.5 : 2.6;
    const wiringLabel = h.wiring === "reversed" ? `${h.pin_map.length}→1` : h.wiring === "1-to-1" ? "1:1" : "custom";
    const badgeText = `${h.id} · ${wiringLabel} · ${h.length_mm}mm ${h.ok ? "✓" : "✕"}`;
    const badgeW = Math.max(110, badgeText.length * 5.7 + 14);

    wireParts.push(`
      <g class="wiring-edge" data-harness-id="${esc(h.id)}" style="cursor:pointer;">
        <path d="M ${p1.x} ${p1.y} C ${midX} ${p1.y}, ${midX} ${p2.y}, ${p2.x} ${p2.y}" fill="none" stroke="${esc(stroke)}" stroke-width="${width}"${dash} opacity="0.9" />
        <rect x="${midX - badgeW / 2}" y="${midY - 11}" width="${badgeW}" height="20" rx="10" fill="${h.ok ? "#ffffff" : "#fdecec"}" stroke="${esc(stroke)}" stroke-width="1.2" />
        <text x="${midX}" y="${midY + 3}" text-anchor="middle" font-family="ui-monospace, monospace" font-size="9.5" font-weight="700" fill="${h.ok ? "#181a1f" : "#c42b2b"}">${esc(badgeText)}</text>
      </g>
    `);
  }

  const totalH = Math.max(leftBottom, rightBottom, topY + hubH) + 32;
  const okCount = harnesses.filter((h) => h.ok).length;

  return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${totalH}" width="${W}" height="${totalH}" style="background:#f8f8f5;border-radius:10px;border:1px solid #e1e1da;">
  <!-- GENERATED BY plm build — DO NOT EDIT DIRECTLY -->
  <text x="32" y="34" font-family="-apple-system, sans-serif" font-size="16" font-weight="700" fill="#181a1f">${esc(assemblyName)} (${esc(assemblyRev)}) — Auto-Generated System Wiring Schematic</text>
  <text x="32" y="54" font-family="ui-monospace, monospace" font-size="11" fill="#646873">${harnesses.length} harnesses (${okCount}/${harnesses.length} pin-for-pin verified) · Dashed = optional · Click any block or wire to inspect</text>
  ${svgParts.join("\n")}
  ${wireParts.join("\n")}
</svg>
`;
}
