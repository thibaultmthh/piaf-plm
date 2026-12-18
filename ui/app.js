import { Viewport3D } from "./viewport3d.js";
import { renderMarkdown } from "./markdown.js";

let bundle = null;
let asmId = null;
let viewport = null;

const state = {
  tab: "explorer", // explorer | assembly | bom | health
  selectedPartId: "pcba_motherboard_v11",
  selectedHarnessId: null,
  selectedFeatureName: null,
  showAllFeatures: false,
  activeStep: 1,
  buildQty: 100,
  search: "",
  bomFilter: "",
  showOptional: true,
};

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function statusPill(status) {
  const map = {
    locked: "pill-ok",
    ordered: "pill-accent",
    received: "pill-ok",
    in_progress: "pill-warn",
    concept: "pill-neutral",
    deprecated: "pill-err",
  };
  return `<span class="pill ${map[status] ?? "pill-neutral"}">${esc(status)}</span>`;
}

function fmtMoney(val, currency = "EUR") {
  const sym = currency === "CNY" ? "¥" : currency === "USD" ? "$" : "€";
  return `${sym}${Number(val).toFixed(2)}`;
}

function compareAssembliesNewestFirst(a, b) {
  const parseRevNum = (rev) => {
    const m = String(rev ?? "").match(/(\d+)/);
    return m ? Number(m[1]) : 0;
  };
  const rankStatus = (s) => (s === "in_progress" ? 2 : s === "concept" ? 1 : 0);
  return (
    rankStatus(b.status) - rankStatus(a.status) ||
    parseRevNum(b.rev) - parseRevNum(a.rev) ||
    String(b.id ?? "").localeCompare(String(a.id ?? ""))
  );
}

function getSortedAssemblyIds(b) {
  return Object.keys(b?.assemblies ?? {}).sort((idA, idB) =>
    compareAssembliesNewestFirst(b.assemblies[idA], b.assemblies[idB])
  );
}

function getDefaultAssemblyId(b) {
  if (b?.primary_assembly_id && b.assemblies?.[b.primary_assembly_id]) {
    return b.primary_assembly_id;
  }
  return getSortedAssemblyIds(b)[0];
}

async function init() {
  const res = await fetch("/api/bundle");
  bundle = await res.json();
  asmId = getDefaultAssemblyId(bundle);

  const canvas = document.getElementById("gl-canvas");
  viewport = new Viewport3D(canvas, (hit) => {
    if (!hit) return;
    if (hit.harness_id) {
      state.selectedHarnessId = hit.harness_id;
      state.selectedPartId = null;
      viewport.selectedHarnessId = hit.harness_id;
      viewport.selectedPartId = null;
    } else {
      state.selectedPartId = hit.part_id;
      state.selectedHarnessId = null;
      viewport.selectedPartId = hit.part_id;
      viewport.selectedHarnessId = null;
    }
    if (state.tab === "explorer") {
      renderLeftPanel();
      renderRightPanel();
    }
    viewport.render();
  });

  bindGlobalEvents();
  const params = new URLSearchParams(window.location.search);
  if (params.get("asm") && bundle.assemblies[params.get("asm")]) {
    asmId = params.get("asm");
  }
  await hydrateFromBundle();
  applyUrlViewParams(params);
}

function applyUrlViewParams(params) {
  if (!params || [...params.keys()].length === 0) return;
  if (params.get("capture") === "1") {
    document.querySelector(".topbar")?.classList.add("hidden");
    document.getElementById("left-panel")?.classList.add("hidden");
    document.getElementById("right-panel")?.classList.add("hidden");
    document.querySelector(".vp-toolbar")?.classList.add("hidden");
    document.querySelector(".vp-stats")?.classList.add("hidden");
    const shell = document.getElementById("view-3d-shell");
    if (shell) {
      shell.style.gridTemplateColumns = "1fr";
      shell.style.height = "100vh";
    }
    const vpWrap = document.querySelector(".viewport-wrap");
    if (vpWrap) vpWrap.style.height = "100vh";
    viewport._resize();
  }
  if (params.get("hide")) {
    for (const pid of params.get("hide").split(",").map((s) => s.trim()).filter(Boolean)) {
      viewport.hiddenParts.add(pid);
    }
  }
  if (params.get("hideHarnesses") === "1") {
    for (const h of bundle.assemblies[asmId]?.harnesses ?? []) {
      viewport.hiddenHarnesses.add(h.id);
    }
  }
  if (params.get("xray") === "1") {
    viewport.xray = true;
    const xEl = document.getElementById("xray-toggle");
    if (xEl) xEl.checked = true;
  }
  if (params.get("collisions") === "1") {
    viewport.showCollisions = true;
    const cEl = document.getElementById("collision-toggle");
    if (cEl) cEl.checked = true;
  }
  if (params.get("select")) {
    const pid = params.get("select");
    state.selectedPartId = pid;
    viewport.selectedPartId = pid;
  }
  if (params.get("feature")) {
    const fname = params.get("feature");
    const feat = (bundle.assemblies[asmId]?.cad_features ?? []).find((f) => f.name === fname);
    if (feat) {
      state.selectedFeatureName = feat.name;
      state.selectedPartId = feat.part_id;
      viewport.selectedPartId = feat.part_id;
      viewport.focusFeature(feat);
    }
  }
  if (params.get("target")) {
    const [tx, ty, tz] = params.get("target").split(",").map(Number);
    if ([tx, ty, tz].every(Number.isFinite)) {
      viewport.target = [tx, tz - 40.0, 22.0 - ty];
    }
  }
  if (params.get("yaw") !== null) viewport.yaw = Number(params.get("yaw"));
  if (params.get("pitch") !== null) viewport.pitch = Number(params.get("pitch"));
  if (params.get("dist") !== null) viewport.dist = Number(params.get("dist"));
  if (params.get("xray") === "0") viewport.xray = false;
  viewport._resize();
  viewport.render();
}

async function hydrateFromBundle() {
  const asmKeys = getSortedAssemblyIds(bundle);
  if (!asmId || !bundle.assemblies[asmId]) asmId = getDefaultAssemblyId(bundle);

  const sel = document.getElementById("assembly-select");
  if (sel) {
    sel.innerHTML = asmKeys
      .map((id) => {
        const a = bundle.assemblies[id];
        return `<option value="${esc(id)}" ${id === asmId ? "selected" : ""}>${esc(a.rev)} — ${esc(id)}</option>`;
      })
      .join("");
  }

  const asm = bundle.assemblies[asmId];
  document.getElementById("product-title").textContent = `${asm.name}`;
  document.getElementById("product-sub").textContent =
    `${asm.bom.length} parts · ${asm.steps.length} steps · ${asm.total_mass_g} g · Est. qty 100 COGS €${asm.cogs_eur_by_qty[100]?.mandatory ?? "—"}`;

  const v = bundle.validation;
  const pill = document.getElementById("health-pill");
  if (v.errors > 0) {
    pill.className = "pill pill-err";
    pill.textContent = `✕ ${v.errors} errors · ${v.warnings} warn`;
  } else if (v.warnings > 0) {
    pill.className = "pill pill-warn";
    pill.textContent = `⚠ PASS · ${v.warnings} drift warnings`;
  } else {
    pill.className = "pill pill-ok";
    pill.textContent = `✓ Zero-Drift Verified`;
  }

  const stats = await viewport.loadBundle(bundle, asmId);
  document.getElementById("vp-stats").textContent = `${stats.meshCount} 3D instances · ${stats.triangles.toLocaleString()} tris`;

  renderAll();
}

function bindGlobalEvents() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll(".vp-btn[data-cam]").forEach((btn) => {
    btn.addEventListener("click", () => viewport.setCameraPreset(btn.dataset.cam));
  });

  const explodeSlider = document.getElementById("explode-slider");
  explodeSlider.addEventListener("input", () => {
    const val = Number(explodeSlider.value);
    document.getElementById("explode-val").textContent = `${val}%`;
    viewport.explode = val / 100;
    viewport.render();
  });

  const xray = document.getElementById("xray-toggle");
  xray.addEventListener("change", () => {
    viewport.xray = xray.checked;
    viewport.render();
  });

  const colToggle = document.getElementById("collision-toggle");
  colToggle.addEventListener("change", () => {
    viewport.showCollisions = colToggle.checked;
    viewport.render();
  });

  document.getElementById("assembly-select")?.addEventListener("change", async (e) => {
    asmId = e.target.value;
    state.activeStep = 1;
    state.selectedHarnessId = null;
    viewport.hiddenParts.clear();
    viewport.hiddenHarnesses.clear();
    viewport.selectedHarnessId = null;
    if (state.tab === "assembly") {
      viewport.maxStep = 1;
      viewport.activeStep = 1;
    }
    await hydrateFromBundle();
  });

  document.getElementById("health-pill").addEventListener("click", () => switchTab("health"));
  document.getElementById("health-pill").style.cursor = "pointer";

  document.getElementById("rebuild-btn").addEventListener("click", async () => {
    const btn = document.getElementById("rebuild-btn");
    btn.textContent = "↻ Rebuilding…";
    btn.disabled = true;
    try {
      const resp = await fetch("/api/rebuild", { method: "POST" });
      const data = await resp.json();
      if (data.ok) {
        bundle = data.bundle;
        await hydrateFromBundle();
      }
    } finally {
      btn.textContent = "↻ Rebuild";
      btn.disabled = false;
    }
  });
}

function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));

  const shell3d = document.getElementById("view-3d-shell");
  const wiringView = document.getElementById("view-wiring");
  const bomView = document.getElementById("view-bom");
  const healthView = document.getElementById("view-health");

  const is3d = tab === "explorer" || tab === "assembly";
  shell3d.classList.toggle("hidden", !is3d);
  wiringView.classList.toggle("hidden", tab !== "wiring");
  bomView.classList.toggle("hidden", tab !== "bom");
  healthView.classList.toggle("hidden", tab !== "health");

  if (tab === "explorer") {
    viewport.maxStep = null;
    viewport.activeStep = null;
    viewport.selectedPartId = state.selectedPartId;
  } else if (tab === "assembly") {
    viewport.maxStep = state.activeStep;
    viewport.activeStep = state.activeStep;
    viewport.selectedPartId = null;
  }

  renderAll();
  if (is3d) {
    requestAnimationFrame(() => {
      viewport._resize();
      viewport.render();
    });
  }
}

function jumpToPart(partId) {
  state.selectedPartId = partId;
  state.selectedHarnessId = null;
  if (viewport) viewport.selectedHarnessId = null;
  switchTab("explorer");
}

function renderAll() {
  if (state.tab === "explorer" || state.tab === "assembly") {
    renderLeftPanel();
    renderRightPanel();
    viewport.render();
  } else if (state.tab === "wiring") {
    renderWiringView();
  } else if (state.tab === "bom") {
    renderBomView();
  } else if (state.tab === "health") {
    renderHealthView();
  }
}

function renderWiringView() {
  const el = document.getElementById("view-wiring");
  const asm = bundle.assemblies[asmId];
  el.innerHTML = `
    <div class="toolbar">
      <div>
        <h3 style="margin:0;">Auto-Generated System Wiring Schematic</h3>
        <div class="muted" style="font-size:12px;">Compiled directly from <code>parts/*/part.json</code> connectors &amp; <code>assembly.json</code> harnesses — zero drift.</div>
      </div>
      <button class="btn btn-primary" id="download-svg-btn">↓ Download WIRING.svg</button>
    </div>
    <div id="wiring-svg-host" style="overflow-x:auto;">${asm.wiring_svg ?? ""}</div>
  `;

  el.querySelector("#download-svg-btn")?.addEventListener("click", () => {
    const blob = new Blob([asm.wiring_svg ?? ""], { type: "image/svg+xml" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${asm.id}_WIRING.svg`;
    a.click();
  });

  el.querySelectorAll(".wiring-node[data-part-id]").forEach((node) => {
    node.addEventListener("click", () => jumpToPart(node.getAttribute("data-part-id")));
  });
  el.querySelectorAll(".wiring-edge[data-harness-id]").forEach((edge) => {
    edge.addEventListener("click", () => {
      state.selectedHarnessId = edge.getAttribute("data-harness-id");
      state.selectedPartId = null;
      if (viewport) {
        viewport.selectedHarnessId = state.selectedHarnessId;
        viewport.selectedPartId = null;
      }
      switchTab("explorer");
    });
  });
}

function renderLeftPanel() {
  const el = document.getElementById("left-panel");
  const asm = bundle.assemblies[asmId];

  if (state.tab === "assembly") {
    el.innerHTML = `
      <div class="panel-header">
        <div class="panel-title">Assembly Steps (${asm.steps.length})</div>
      </div>
      <div>
        ${asm.steps
          .map(
            (s) => `
          <div class="step-item ${s.step === state.activeStep ? "active" : ""}" data-step="${s.step}">
            <div class="step-num">STEP ${String(s.step).padStart(2, "0")} · ${esc(s.phase)}</div>
            <div class="step-title">${esc(s.title)}</div>
            <div class="step-phase">${s.instances.length} items${s.checks.some((c) => c.critical) ? " · ⚠ critical check" : ""}</div>
          </div>`
          )
          .join("")}
      </div>
    `;
    el.querySelectorAll(".step-item").forEach((item) => {
      item.addEventListener("click", () => {
        state.activeStep = Number(item.dataset.step);
        viewport.maxStep = state.activeStep;
        viewport.activeStep = state.activeStep;
        renderLeftPanel();
        renderRightPanel();
        viewport.render();
      });
    });
    return;
  }

  // Explorer: Part Tree scoped to parts used in the active assembly variant
  const asmPartIds = new Set(asm.bom.map((b) => b.part_id));
  const q = state.search.toLowerCase();
  const byCat = new Map();
  for (const p of Object.values(bundle.parts)) {
    if (!asmPartIds.has(p.id)) continue;
    if (q && !p.id.toLowerCase().includes(q) && !p.name.toLowerCase().includes(q) && !p.category.toLowerCase().includes(q)) continue;
    const list = byCat.get(p.category) ?? [];
    list.push(p);
    byCat.set(p.category, list);
  }

  // Parts that have 3D geometry either via part.model OR via instance-level geometry (tapes/Kapton/EVA!)
  const partsWithInstGeo = new Set();
  const partColorFromInst = new Map();
  for (const s of asm.steps) {
    for (const inst of s.instances) {
      if (Array.isArray(inst.geometry) && inst.geometry.length > 0) {
        partsWithInstGeo.add(inst.part_id);
        if (!partColorFromInst.has(inst.part_id) && inst.geometry[0].color) {
          partColorFromInst.set(inst.part_id, inst.geometry[0].color);
        }
      }
    }
  }

  const groupsHtml = [...byCat.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(
      ([cat, parts]) => `
      <div class="cat-group">
        <div class="cat-label">${esc(cat)} (${parts.length})</div>
        ${parts
          .map((p) => {
            const has3d = Boolean(p.model) || partsWithInstGeo.has(p.id);
            const color = p.model?.color ?? partColorFromInst.get(p.id) ?? "#c5c9d1";
            const hidden = viewport.hiddenParts.has(p.id);
            return `
            <div class="tree-item ${p.id === state.selectedPartId ? "selected" : ""}" data-pid="${p.id}" style="${hidden ? "opacity:0.55;" : ""}">
              <div class="tree-item-main">
                ${has3d ? `<input type="checkbox" class="eye-btn" data-eye="${p.id}" ${hidden ? "" : "checked"} title="Show / hide in 3D" style="margin:0;cursor:pointer;accent-color:var(--accent);" />` : `<span style="width:13px;display:inline-block;"></span>`}
                <span class="swatch" style="background:${esc(color)}"></span>
                <span class="tree-name" title="${esc(p.name)}">${esc(p.name)}</span>
              </div>
              <span class="tree-kind">${has3d ? (p.kind === "consumable" ? "3D·ADH" : "3D") : "—"}</span>
            </div>`;
          })
          .join("")}
      </div>`
    )
    .join("");

  const all3dIds = Object.values(bundle.parts)
    .filter((p) => asmPartIds.has(p.id) && (Boolean(p.model) || partsWithInstGeo.has(p.id)))
    .map((p) => p.id);
  const allHarnessIds = (asm.harnesses ?? []).map((h) => h.id);
  const visibleCount =
    all3dIds.filter((id) => !viewport.hiddenParts.has(id)).length +
    allHarnessIds.filter((id) => !viewport.hiddenHarnesses.has(id)).length;
  const total3d = all3dIds.length + allHarnessIds.length;

  const harnessesHtml = (asm.harnesses ?? []).length
    ? `<div class="cat-group">
        <div class="cat-label">Harnesses &amp; FPC (${asm.harnesses.length})</div>
        ${asm.harnesses
          .filter((h) => !q || h.id.toLowerCase().includes(q) || h.name.toLowerCase().includes(q))
          .map((h) => {
            const hidden = viewport.hiddenHarnesses.has(h.id);
            const warn = h.issues.some((i) => i.severity === "warning" || i.severity === "error");
            return `
            <div class="tree-item ${h.id === state.selectedHarnessId ? "selected" : ""}" data-hid="${h.id}" style="${hidden ? "opacity:0.55;" : ""}">
              <div class="tree-item-main">
                <input type="checkbox" class="h-eye-btn" data-heye="${h.id}" ${hidden ? "" : "checked"} title="Show / hide harness" style="margin:0;cursor:pointer;accent-color:var(--accent);" />
                <span class="swatch" style="background:${esc(h.ok ? h.color : "#c42b2b")}"></span>
                <span class="tree-name" title="${esc(h.name)}">${esc(h.name)}</span>
              </div>
              <span class="tree-kind" style="${!h.ok ? "color:var(--err)" : warn ? "color:var(--warn)" : ""}">${h.kind === "ribbon" ? "FPC" : "CBL"}</span>
            </div>`;
          })
          .join("")}
      </div>`
    : "";

  const allFeatures = asm.cad_features ?? [];
  const matchedFeatures = allFeatures.filter(
    (f) => !q || f.name.toLowerCase().includes(q) || f.desc.toLowerCase().includes(q) || f.part_id.toLowerCase().includes(q)
  );
  const showFeaturesList = Boolean(q) || state.showAllFeatures;
  const featuresHtml = allFeatures.length
    ? `<div class="cat-group">
        <div class="cat-label" id="toggle-features-hdr" style="cursor:pointer;display:flex;justify-content:space-between;align-items:center;" title="Click to expand/collapse named CAD sub-features">
          <span>CAD Features (${matchedFeatures.length}/${allFeatures.length})</span>
          <span style="font-size:10px;opacity:0.7;">${showFeaturesList ? "▾" : "▸"}</span>
        </div>
        ${showFeaturesList
          ? matchedFeatures
              .map(
                (f) => `
            <div class="tree-item ${f.name === state.selectedFeatureName ? "selected" : ""}" data-feat="${esc(f.name)}" title="${esc(f.desc)} (${f.center.join(", ")})">
              <div class="tree-item-main">
                <span class="swatch" style="background:#06b6d4"></span>
                <span class="tree-name mono" style="font-size:11px;">${esc(f.name)}</span>
              </div>
              <span class="tree-kind" style="color:#06b6d4;">CAD</span>
            </div>`
              )
              .join("")
          : ""}
      </div>`
    : "";

  el.innerHTML = `
    <div class="panel-header">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
        <div class="panel-title">Graph (${visibleCount}/${total3d} 3D shown)</div>
      </div>
      <div style="display:flex;gap:4px;margin-top:7px;">
        <button id="btn-show-all" class="btn btn-sm" style="flex:1;" title="Show all 3D parts & harnesses">Show All</button>
        <button id="btn-hide-all" class="btn btn-sm" style="flex:1;" title="Hide all 3D parts & harnesses">Hide All</button>
        <button id="btn-isolate" class="btn btn-sm" style="flex:1;" title="Show only the selected item">Isolate</button>
      </div>
      <input id="part-search" class="search-input" placeholder="Search parts, cables &amp; CAD features (e.g. btn_clip_l)…" value="${esc(state.search)}" />
    </div>
    <div>${featuresHtml}${harnessesHtml}${groupsHtml}</div>
  `;

  el.querySelector("#btn-show-all").addEventListener("click", () => {
    viewport.hiddenParts.clear();
    viewport.hiddenHarnesses.clear();
    renderLeftPanel();
    viewport.render();
  });

  el.querySelector("#btn-hide-all").addEventListener("click", () => {
    for (const id of all3dIds) viewport.hiddenParts.add(id);
    for (const id of allHarnessIds) viewport.hiddenHarnesses.add(id);
    renderLeftPanel();
    viewport.render();
  });

  el.querySelector("#btn-isolate").addEventListener("click", () => {
    if (!state.selectedPartId && !state.selectedHarnessId) return;
    for (const id of all3dIds) viewport.hiddenParts.add(id);
    for (const id of allHarnessIds) viewport.hiddenHarnesses.add(id);
    if (state.selectedPartId) viewport.hiddenParts.delete(state.selectedPartId);
    if (state.selectedHarnessId) viewport.hiddenHarnesses.delete(state.selectedHarnessId);
    renderLeftPanel();
    viewport.render();
  });

  const searchEl = el.querySelector("#part-search");
  searchEl.addEventListener("input", () => {
    state.search = searchEl.value;
    renderLeftPanel();
    const next = el.querySelector("#part-search");
    next.focus();
    next.setSelectionRange(state.search.length, state.search.length);
  });

  el.querySelector("#toggle-features-hdr")?.addEventListener("click", () => {
    state.showAllFeatures = !state.showAllFeatures;
    renderLeftPanel();
  });

  el.querySelectorAll(".tree-item[data-feat]").forEach((row) => {
    row.addEventListener("click", () => {
      const feat = allFeatures.find((f) => f.name === row.dataset.feat);
      if (!feat) return;
      state.selectedFeatureName = feat.name;
      state.selectedPartId = feat.part_id;
      state.selectedHarnessId = null;
      viewport.selectedPartId = feat.part_id;
      viewport.selectedHarnessId = null;
      viewport.hiddenParts.delete(feat.part_id);
      viewport.focusFeature(feat);
      const xrayEl = document.getElementById("xray-toggle");
      if (xrayEl) xrayEl.checked = true;
      renderLeftPanel();
      renderRightPanel();
    });
  });

  el.querySelectorAll(".tree-item[data-pid]").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest(".eye-btn")) return;
      state.selectedPartId = row.dataset.pid;
      state.selectedHarnessId = null;
      state.selectedFeatureName = null;
      viewport.selectedPartId = row.dataset.pid;
      viewport.selectedHarnessId = null;
      viewport.clearFocusFeature();
      renderLeftPanel();
      renderRightPanel();
      viewport.render();
    });
  });

  el.querySelectorAll(".tree-item[data-hid]").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest(".h-eye-btn")) return;
      state.selectedHarnessId = row.dataset.hid;
      state.selectedPartId = null;
      state.selectedFeatureName = null;
      viewport.selectedHarnessId = row.dataset.hid;
      viewport.selectedPartId = null;
      viewport.clearFocusFeature();
      renderLeftPanel();
      renderRightPanel();
      viewport.render();
    });
  });

  el.querySelectorAll(".h-eye-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const hid = btn.dataset.heye;
      if (viewport.hiddenHarnesses.has(hid)) viewport.hiddenHarnesses.delete(hid);
      else viewport.hiddenHarnesses.add(hid);
      renderLeftPanel();
      viewport.render();
    });
  });

  el.querySelectorAll(".eye-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const pid = btn.dataset.eye;
      if (viewport.hiddenParts.has(pid)) viewport.hiddenParts.delete(pid);
      else viewport.hiddenParts.add(pid);
      renderLeftPanel();
      viewport.render();
    });
  });
}

function renderRightPanel() {
  const el = document.getElementById("right-panel");
  const asm = bundle.assemblies[asmId];

  if (state.tab === "assembly") {
    const s = asm.steps.find((x) => x.step === state.activeStep) ?? asm.steps[0];
    el.innerHTML = `
      <div class="panel-header" style="display:flex;justify-content:space-between;align-items:center;">
        <div>
          <div class="panel-title">Step ${s.step} of ${asm.steps.length} · ${esc(s.phase)}</div>
          <div style="font-weight:700;font-size:14px;margin-top:2px;">${esc(s.title)}</div>
        </div>
        <div style="display:flex;gap:4px;">
          <button class="btn btn-sm" id="prev-step" ${s.step <= 1 ? "disabled" : ""}>←</button>
          <button class="btn btn-sm btn-primary" id="next-step" ${s.step >= asm.steps.length ? "disabled" : ""}>Next →</button>
        </div>
      </div>
      <div class="inspector-body">
        ${s.tools.length ? `<div class="section-card"><h4>Tools Required</h4><div>${s.tools.map((t) => `<span class="tier-chip">${esc(t)}</span>`).join(" ")}</div></div>` : ""}

        <div class="section-card">
          <h4>Parts Installed (${s.instances.length})</h4>
          ${s.instances
            .map((inst) => {
              const p = bundle.parts[inst.part_id];
              const b = inst.bonding;
              const bondLine = b
                ? `<div style="font-size:10.5px;margin-top:2px;color:var(--accent);">
                    ${b.mode === "double_sided" ? `Double-sided: <strong>${esc(b.sticks_to)}</strong> ↔ <strong>${esc(b.bonds_to ?? "")}</strong>` : `Sticks to: <strong>${esc(b.sticks_to)}</strong>${b.presses_against ? ` · Presses against: <strong>${esc(b.presses_against)}</strong>` : ""}`}
                  </div>`
                : "";
              return `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:5px 0;border-bottom:1px solid var(--border);">
                <div style="min-width:0;">
                  <span class="part-link" data-jump="${inst.part_id}">${esc(inst.label ?? p?.name ?? inst.part_id)}</span>
                  <div class="mono muted" style="font-size:10px;">${esc(inst.part_id)}</div>
                  ${bondLine}
                </div>
                <span class="mono" style="font-weight:600;white-space:nowrap;flex-shrink:0;">×${inst.qty} ${esc(p?.unit ?? "")}</span>
              </div>`;
            })
            .join("")}
        </div>

        ${
          s.checks.length
            ? `<div class="section-card">
                <h4>Verification &amp; QC Checks</h4>
                ${s.checks
                  .map(
                    (c) => `<div class="check-row ${c.critical ? "critical" : ""}">
                      <span class="pill ${c.critical ? "pill-err" : "pill-neutral"}" style="flex-shrink:0;">${esc(c.type)}</span>
                      <span>${esc(c.desc)}</span>
                    </div>`
                  )
                  .join("")}
              </div>`
            : ""
        }

        ${(() => {
          const stepStackups = (asm.stackups ?? []).filter((st) => st.step === s.step);
          if (!stepStackups.length) return "";
          return `<div class="section-card">
            <h4>Adhesive &amp; Compression Stackup (${stepStackups.length})</h4>
            ${stepStackups
              .map(
                (st) => `<div class="quote-card" style="margin-bottom:6px;">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                    <strong style="font-size:11.5px;">${esc(st.name)}</strong>
                    <span class="pill ${st.ok ? "pill-ok" : "pill-err"}">${st.ok ? "✓ Fit" : "✕ Overfill"}</span>
                  </div>
                  <div class="mono muted" style="font-size:10.5px;margin-top:4px;">
                    Gap: <strong>${st.available_gap_mm} mm</strong> · Nom: ${st.total_nominal_mm} mm · Comp: <strong>${st.total_compressed_mm} mm</strong>${st.compression_pct > 0 ? ` (${st.compression_pct}% comp)` : ` (+${st.clearance_mm} mm margin)`}
                  </div>
                </div>`
              )
              .join("")}
          </div>`;
        })()}

        ${
          s.doc_md
            ? `<div class="section-card">
                <h4>Step Notes (Markdown)</h4>
                <div class="md-body">${renderMarkdown(s.doc_md)}</div>
              </div>`
            : ""
        }
      </div>
    `;

    el.querySelector("#prev-step")?.addEventListener("click", () => {
      if (state.activeStep > 1) {
        state.activeStep--;
        viewport.maxStep = state.activeStep;
        viewport.activeStep = state.activeStep;
        renderAll();
      }
    });
    el.querySelector("#next-step")?.addEventListener("click", () => {
      if (state.activeStep < asm.steps.length) {
        state.activeStep++;
        viewport.maxStep = state.activeStep;
        viewport.activeStep = state.activeStep;
        renderAll();
      }
    });
    el.querySelectorAll("[data-jump]").forEach((lnk) => {
      lnk.addEventListener("click", () => jumpToPart(lnk.dataset.jump));
    });
    return;
  }

  // Explorer: Harness Inspector if a harness/cable is selected
  if (state.selectedHarnessId) {
    const h = (asm.harnesses ?? []).find((x) => x.id === state.selectedHarnessId);
    if (h) {
      const bendOk = h.actual_min_bend_radius_mm >= h.min_bend_radius_mm;
      const lenOk = h.length_mm >= h.path_length_mm * 1.05;
      el.innerHTML = `
        <div class="panel-header">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <span class="mono muted" style="font-size:11px;">${esc(h.id)} · ${esc(h.kind.toUpperCase())}</span>
            <span class="pill ${h.ok ? "pill-ok" : "pill-err"}">${h.ok ? "✓ Electrical OK" : "✕ Electrical Error"}</span>
          </div>
          <div style="font-weight:700;font-size:15px;margin-top:4px;">${esc(h.name)}</div>
        </div>
        <div class="inspector-body">
          <div class="section-card">
            <h4>Endpoints &amp; Geometry</h4>
            <div class="kv-grid">
              <div><div class="kv-label">From</div><div class="kv-val mono"><span class="part-link" data-jump="${h.from.part_id}">${esc(h.from.part_id)}</span>.${esc(h.from.connector_id)}</div></div>
              <div><div class="kv-label">To</div><div class="kv-val mono"><span class="part-link" data-jump="${h.to.part_id}">${esc(h.to.part_id)}</span>.${esc(h.to.connector_id)}</div></div>
              <div><div class="kv-label">Connector Family</div><div class="kv-val mono">${esc(h.from.family)}</div></div>
              <div><div class="kv-label">Wiring Mode</div><div class="kv-val mono">${esc(Array.isArray(h.wiring) ? "custom" : h.wiring)}</div></div>
              <div><div class="kv-label">Path / Cable Length</div><div class="kv-val mono" style="color:${lenOk ? "var(--ok)" : "var(--err)"}">${h.path_length_mm} / ${h.length_mm} mm (${h.slack_mm >= 0 ? "+" : ""}${h.slack_mm})</div></div>
              <div><div class="kv-label">Min Bend Radius</div><div class="kv-val mono" style="color:${bendOk ? "var(--ok)" : "var(--warn)"}">${h.actual_min_bend_radius_mm} mm (min ${h.min_bend_radius_mm})</div></div>
            </div>
            ${h.part_id ? `<div style="margin-top:8px;font-size:11px;">BOM Part: <span class="part-link mono" data-jump="${h.part_id}">${esc(h.part_id)}</span></div>` : ""}
          </div>

          ${
            h.issues.length
              ? `<div class="section-card">
                  <h4>Routing &amp; Electrical Checks (${h.issues.length})</h4>
                  ${h.issues
                    .map(
                      (iss) => `<div class="check-row ${iss.severity === "error" ? "critical" : ""}">
                        <span class="pill ${iss.severity === "error" ? "pill-err" : iss.severity === "warning" ? "pill-warn" : "pill-neutral"}" style="flex-shrink:0;">${esc(iss.code)}</span>
                        <span>${esc(iss.message)}</span>
                      </div>`
                    )
                    .join("")}
                </div>`
              : ""
          }

          <div class="section-card">
            <h4>Pin-by-Pin Wiring Table (${h.pin_map.length} pins)</h4>
            <div style="max-height:280px;overflow-y:auto;">
              <table class="sub-bom-table">
                <thead><tr><th>${esc(h.from.connector_id)}</th><th>Net</th><th>→</th><th>${esc(h.to.connector_id)}</th><th>Net</th><th>OK</th></tr></thead>
                <tbody>
                  ${h.pin_map
                    .map(
                      (r) => `<tr style="${r.ok ? "" : "background:var(--err-bg);"}">
                        <td class="mono">#${r.from_pin}</td>
                        <td class="mono"><strong>${esc(r.from_net)}</strong></td>
                        <td class="muted">→</td>
                        <td class="mono">#${r.to_pin}</td>
                        <td class="mono"><strong>${esc(r.to_net)}</strong></td>
                        <td style="color:${r.ok ? "var(--ok)" : "var(--err)"};font-weight:700;">${r.ok ? "✓" : "✕"}</td>
                      </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      `;
      el.querySelectorAll("[data-jump]").forEach((lnk) => lnk.addEventListener("click", () => jumpToPart(lnk.dataset.jump)));
      return;
    }
  }

  // Explorer: Part Inspector
  const p = bundle.parts[state.selectedPartId];
  if (!p) {
    el.innerHTML = `<div class="inspector-body muted">Click any part in the 3D viewport or tree to inspect it.</div>`;
    return;
  }

  const pricingHtml = p.pricing?.length
    ? p.pricing
        .map(
          (q) => `
        <div class="quote-card">
          <div class="quote-head">
            <span class="quote-vendor">${esc(q.vendor)}</span>
            ${q.link ? `<a class="quote-link" href="${esc(q.link)}" target="_blank" rel="noopener">Open Supplier ↗</a>` : ""}
          </div>
          ${q.sku || q.search_query || q.lead_time_days ? `<div class="muted mono" style="font-size:10px;margin-top:3px;">${[q.sku ? `SKU: ${q.sku}` : "", q.search_query ? `Query: ${q.search_query}` : "", q.lead_time_days ? `${q.lead_time_days}d lead` : ""].filter(Boolean).join(" · ")}</div>` : ""}
          <div class="tier-chips">
            ${q.tiers.map((t) => `<span class="tier-chip">≥${t.qty}: ${fmtMoney(t.unit, q.currency)}</span>`).join("")}
          </div>
          ${q.notes ? `<div class="muted" style="font-size:11px;margin-top:5px;">${esc(q.notes)}</div>` : ""}
        </div>`
        )
        .join("")
    : `<div class="muted">No supplier quotes yet.</div>`;

  const kicadHtml = p.kicad_bom?.length
    ? `<div class="section-card">
        <h4>Auto-Ingested KiCad Sub-BOM (${p.kicad_bom.length} unique · ${p.kicad_bom.reduce((a, b) => a + b.qty, 0)} placements)</h4>
        <div style="max-height:210px;overflow-y:auto;">
          <table class="sub-bom-table">
            <thead><tr><th>Comment</th><th>Qty</th><th>LCSC</th><th>RefDes</th></tr></thead>
            <tbody>
              ${p.kicad_bom
                .map(
                  (line) => `<tr>
                  <td><strong>${esc(line.comment)}</strong></td>
                  <td class="mono">${line.qty}</td>
                  <td class="mono"><a href="https://www.lcsc.com/search?q=${encodeURIComponent(line.lcsc)}" target="_blank" rel="noopener" style="color:var(--accent);text-decoration:none;">${esc(line.lcsc)}</a></td>
                  <td class="mono muted" style="font-size:10px;">${esc(line.designators.slice(0, 5).join(", "))}${line.designators.length > 5 ? ` +${line.designators.length - 5}` : ""}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>`
    : "";

  const mdHtml = p.markdown_files?.length
    ? p.markdown_files
        .map(
          (m) => `<div class="section-card">
            <h4>${esc(m.name)} (Free-Form Markdown)</h4>
            <div class="md-body">${renderMarkdown(m.content)}</div>
          </div>`
        )
        .join("")
    : "";

  const adrHtml = p.linked_decisions?.length
    ? `<div class="section-card">
        <h4>Linked Decisions (ADRs)</h4>
        ${p.linked_decisions.map((d) => `<div style="margin-bottom:4px;"><span class="pill pill-accent">${esc(d.id)}</span> <strong>${esc(d.title)}</strong></div>`).join("")}
      </div>`
    : "";

  const invHtml = p.invariants?.length
    ? `<div class="section-card">
        <h4>Automated Invariants (${p.invariants.length})</h4>
        ${p.invariants.map((inv) => `<div class="check-row"><span class="pill pill-ok">✓ ${esc(inv.id)}</span><span>${esc(inv.description)}</span></div>`).join("")}
      </div>`
    : "";

  const activeFeat = state.selectedFeatureName
    ? (asm.cad_features ?? []).find((f) => f.name === state.selectedFeatureName)
    : null;
  const featHtml = activeFeat
    ? `<div class="section-card" style="border-color:#06b6d4;background:rgba(6,182,212,0.08);">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
          <h4 style="margin:0;color:#0891b2;">Focused CAD Feature · <span class="mono">${esc(activeFeat.name)}</span></h4>
          <button id="btn-clear-feat" class="btn btn-sm">Clear</button>
        </div>
        <div style="font-size:12px;margin-top:6px;">${esc(activeFeat.desc)}</div>
        <div class="kv-grid" style="margin-top:8px;">
          <div><div class="kv-label">Center (mm)</div><div class="kv-val mono">[${activeFeat.center.join(", ")}]</div></div>
          <div><div class="kv-label">Size (mm)</div><div class="kv-val mono">${activeFeat.size.join(" × ")}</div></div>
        </div>
      </div>`
    : "";

  el.innerHTML = `
    <div class="panel-header">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <span class="mono muted" style="font-size:11px;">${esc(p.id)}</span>
        ${statusPill(p.status)}
      </div>
      <div style="font-weight:700;font-size:15px;margin-top:4px;">${esc(p.name)}</div>
    </div>
    <div class="inspector-body">
      ${featHtml}
      <div class="section-card">
        <h4>Interface &amp; Specs</h4>
        <div class="kv-grid">
          <div><div class="kv-label">Kind</div><div class="kv-val mono">${esc(p.kind)}</div></div>
          <div><div class="kv-label">Category</div><div class="kv-val">${esc(p.category)}</div></div>
          <div><div class="kv-label">Mass</div><div class="kv-val">${p.mass_g != null ? `${p.mass_g} g` : "—"}</div></div>
          <div><div class="kv-label">Rev / MPN</div><div class="kv-val mono">${esc(p.mpn ?? p.rev ?? "—")}</div></div>
          ${p.stl_meta ? `<div style="grid-column:1/-1;"><div class="kv-label">3D Mesh BBox (mm)</div><div class="kv-val mono">${p.stl_meta.bbox_mm.size.join(" × ")} (${p.stl_meta.triangles.toLocaleString()} tris)</div></div>` : ""}
          ${p.material ? `<div style="grid-column:1/-1;"><div class="kv-label">Material</div><div class="kv-val">${esc(p.material)}</div></div>` : ""}
        </div>
      </div>

      <div class="section-card">
        <h4>Suppliers &amp; Tiered Pricing</h4>
        ${pricingHtml}
      </div>

      ${
        p.fab_files?.length
          ? `<div class="section-card">
              <h4>Fab &amp; 3D-Print Files (${p.fab_files.length})</h4>
              <div style="display:flex;flex-direction:column;gap:5px;">
                ${p.fab_files
                  .map(
                    (f) => `<a class="btn btn-sm" href="${esc(f.url)}" download="${esc(f.filename)}" style="text-decoration:none;display:flex;justify-content:space-between;align-items:center;">
                      <span>↓ ${esc(f.label)}</span>
                      <span class="mono muted" style="font-size:10px;">${esc(f.filename)}</span>
                    </a>`
                  )
                  .join("")}
              </div>
            </div>`
          : ""
      }

      ${invHtml}
      ${adrHtml}
      ${kicadHtml}
      ${mdHtml}

      <div class="section-card">
        <h4>Where Used</h4>
        ${p.where_used?.length ? p.where_used.map((w) => `<div class="mono" style="font-size:11px;">${esc(w.assembly_id)} → Step ${w.step} (${esc(w.instance_id)} ×${w.qty})</div>`).join("") : `<span class="muted">Not used in any assembly</span>`}
      </div>
    </div>
  `;
  el.querySelector("#btn-clear-feat")?.addEventListener("click", () => {
    state.selectedFeatureName = null;
    viewport.clearFocusFeature();
    renderLeftPanel();
    renderRightPanel();
  });
}

function renderBomView() {
  const el = document.getElementById("view-bom");
  const asm = bundle.assemblies[asmId];
  const qty = state.buildQty;
  const cogs = asm.cogs_eur_by_qty[qty];
  const filtered = asm.bom.filter((l) => {
    if (!state.showOptional && l.optional) return false;
    if (state.bomFilter && !l.part_id.includes(state.bomFilter.toLowerCase()) && !l.name.toLowerCase().includes(state.bomFilter.toLowerCase())) return false;
    return true;
  });

  const coveredCount = asm.bom.filter((l) => !l.optional && l.ordered_qty >= l.qty_per_unit).length;
  const mandatoryCount = asm.bom.filter((l) => !l.optional).length;

  el.innerHTML = `
    <div class="kpi-row">
      <div class="kpi-card">
        <div class="kpi-label">Mandatory COGS (Qty ${qty})</div>
        <div class="kpi-value">€${cogs.mandatory.toFixed(2)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">With Optional Parts</div>
        <div class="kpi-value">€${cogs.with_optional.toFixed(2)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Estimated Mass</div>
        <div class="kpi-value">${asm.total_mass_g} g</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Proto1 Coverage (Orders)</div>
        <div class="kpi-value">${coveredCount} / ${mandatoryCount}</div>
      </div>
    </div>

    <div class="toolbar">
      <div style="display:flex;align-items:center;gap:10px;">
        <span class="panel-title">Build Quantity:</span>
        <div class="qty-pills">
          ${bundle.build_quantities.map((bq) => `<button class="qty-btn ${bq === qty ? "active" : ""}" data-bq="${bq}">${bq}</button>`).join("")}
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:10px;">
        <input id="bom-search" class="search-input" style="margin:0;width:220px;" placeholder="Filter BOM…" value="${esc(state.bomFilter)}" />
        <label style="display:flex;align-items:center;gap:5px;font-size:12px;">
          <input type="checkbox" id="opt-toggle" ${state.showOptional ? "checked" : ""} /> Show optional
        </label>
        <button class="btn btn-primary" id="export-csv-btn">↓ Export CSV</button>
      </div>
    </div>

    <table class="data-table">
      <thead>
        <tr>
          <th>Part</th>
          <th>Kind</th>
          <th>Qty / Unit</th>
          <th>Unit (€)</th>
          <th>Ext (€)</th>
          <th>Best Vendor @ Qty ${qty}</th>
          <th>Proto1 Ordered</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        ${filtered
          .map((l) => {
            const q = l.quotes_by_build_qty[qty];
            const ext = q ? q.unit_eur * l.qty_per_unit : null;
            const procPill =
              l.received_qty >= l.qty_per_unit
                ? `<span class="pill pill-ok">Received (${l.received_qty})</span>`
                : l.ordered_qty >= l.qty_per_unit
                ? `<span class="pill pill-accent">Ordered (${l.ordered_qty})</span>`
                : `<span class="pill pill-neutral">To order</span>`;
            return `<tr>
              <td>
                <span class="part-link" data-jump="${l.part_id}">${esc(l.name)}</span>
                ${l.optional ? `<span class="pill pill-neutral" style="margin-left:4px;">opt</span>` : ""}
                <div class="mono muted" style="font-size:10px;">${esc(l.part_id)} · Step ${l.steps.join(",")}</div>
              </td>
              <td class="mono">${esc(l.kind)}</td>
              <td class="mono">${l.qty_per_unit} ${esc(l.unit)}</td>
              <td class="mono">${q ? `€${q.unit_eur.toFixed(3)}` : "—"}</td>
              <td class="mono" style="font-weight:700;">${ext != null ? `€${ext.toFixed(2)}` : "—"}</td>
              <td>
                ${q ? (q.link ? `<a class="quote-link" href="${esc(q.link)}" target="_blank" rel="noopener">${esc(q.vendor)} ↗</a>` : esc(q.vendor)) : "—"}
              </td>
              <td>${procPill}</td>
              <td>${statusPill(l.status)}</td>
            </tr>`;
          })
          .join("")}
      </tbody>
    </table>

    ${(() => {
      const lcsc = bundle.lcsc_sourcing;
      if (!lcsc) return "";
      const smtBatch = lcsc.smt_bom_usd_by_batch?.[qty];
      const priceAtQty = (tiers, totalQty) => {
        if (!tiers?.length) return null;
        let chosen = tiers[0];
        for (const t of tiers) { if (t.qty <= totalQty) chosen = t; }
        return chosen.usd;
      };
      return `
        <h3 style="margin:26px 0 8px;">LCSC / JLCPCB SMT Component Sourcing (${lcsc.unique_parts} unique · ${lcsc.total_placements} placements)</h3>
        <div class="muted" style="font-size:12px;margin-bottom:10px;">
          <strong>${lcsc.basic_parts} Basic</strong> · <strong>${lcsc.extended_parts} Extended</strong>
          ${smtBatch && smtBatch.components_usd > 0 ? ` · SMT Parts: <strong>$${smtBatch.components_usd.toFixed(2)}</strong> + Feeder Fees: <strong>$${smtBatch.feeder_fee_per_unit_usd.toFixed(2)}</strong> = <strong>$${smtBatch.total_per_unit_usd.toFixed(2)} / panel @ Qty ${qty}</strong>` : ` ($${lcsc.extended_feeder_fee_usd} feeder fees → <strong>$${smtBatch ? smtBatch.feeder_fee_per_unit_usd.toFixed(2) : "—"} / unit @ Qty ${qty}</strong>)`} ·
          ${lcsc.flagged_risk_count > 0 ? `<span style="color:var(--warn);font-weight:700;">⚠ ${lcsc.flagged_risk_count} stock-verify risks</span>` : `<span style="color:var(--ok);font-weight:700;">✓ All stock verified</span>`}
          ${lcsc.updated_at ? ` · Synced ${esc(lcsc.updated_at.slice(0, 10))}` : ` · Run <code>pnpm lcsc -- --refresh</code> for live stock &amp; pricing`}
        </div>
        <table class="data-table">
          <thead><tr><th>LCSC</th><th>MPN / Description</th><th>Tier</th><th>Qty</th><th>Unit ($)</th><th>Ext ($)</th><th>Stock</th><th>Status</th><th>Designators</th></tr></thead>
          <tbody>
            ${lcsc.parts
              .map((cp) => {
                const unitUsd = priceAtQty(cp.price_tiers_usd, cp.qty_per_panel * qty);
                const extUsd = unitUsd != null ? unitUsd * cp.qty_per_panel : null;
                return `<tr>
                <td class="mono"><a class="quote-link" href="https://www.lcsc.com/search?q=${encodeURIComponent(cp.lcsc)}" target="_blank" rel="noopener">${esc(cp.lcsc)} ↗</a></td>
                <td><strong>${esc(cp.mpn)}</strong>${cp.manufacturer ? `<div class="muted" style="font-size:10px;">${esc(cp.manufacturer)}</div>` : ""}</td>
                <td><span class="pill ${cp.tier === "Basic" ? "pill-ok" : "pill-neutral"}">${esc(cp.tier)}</span></td>
                <td class="mono">${cp.qty_per_panel}</td>
                <td class="mono">${unitUsd != null ? `$${unitUsd.toFixed(4)}` : "—"}</td>
                <td class="mono" style="font-weight:700;">${extUsd != null ? `$${extUsd.toFixed(2)}` : "—"}</td>
                <td class="mono">${cp.stock != null ? cp.stock.toLocaleString() : "—"}</td>
                <td><span class="pill ${cp.risk === "ok" ? "pill-ok" : cp.risk === "verify_stock" ? "pill-warn" : "pill-err"}">${esc(cp.risk)}</span></td>
                <td class="mono muted" style="font-size:10px;">${esc(cp.designators.slice(0, 5).join(", "))}${cp.designators.length > 5 ? ` +${cp.designators.length - 5}` : ""}</td>
              </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      `;
    })()}
  `;

  el.querySelectorAll(".qty-btn").forEach((b) => {
    b.addEventListener("click", () => { state.buildQty = Number(b.dataset.bq); renderBomView(); });
  });
  el.querySelector("#opt-toggle").addEventListener("change", (e) => { state.showOptional = e.target.checked; renderBomView(); });
  const bs = el.querySelector("#bom-search");
  bs.addEventListener("input", () => {
    state.bomFilter = bs.value;
    renderBomView();
    const next = el.querySelector("#bom-search");
    next.focus();
    next.setSelectionRange(state.bomFilter.length, state.bomFilter.length);
  });
  el.querySelectorAll("[data-jump]").forEach((lnk) => lnk.addEventListener("click", () => jumpToPart(lnk.dataset.jump)));

  el.querySelector("#export-csv-btn").addEventListener("click", () => {
    const header = ["part_id", "name", "kind", "qty_per_unit", "unit", "unit_eur", "ext_eur", "vendor", "link", "status"];
    const rows = filtered.map((l) => {
      const q = l.quotes_by_build_qty[qty];
      return [l.part_id, `"${l.name}"`, l.kind, l.qty_per_unit, l.unit, q ? q.unit_eur.toFixed(4) : "", q ? (q.unit_eur * l.qty_per_unit).toFixed(2) : "", q ? `"${q.vendor}"` : "", q?.link ?? "", l.status].join(",");
    });
    const blob = new Blob([[header.join(","), ...rows].join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${asm.id}_BOM_qty${qty}.csv`;
    a.click();
  });
}

function renderHealthView() {
  const el = document.getElementById("view-health");
  const v = bundle.validation;

  el.innerHTML = `
    <div class="kpi-row">
      <div class="kpi-card"><div class="kpi-label">Validation Status</div><div class="kpi-value" style="color:${v.ok ? "var(--ok)" : "var(--err)"}">${v.ok ? "PASS" : "FAIL"}</div></div>
      <div class="kpi-card"><div class="kpi-label">Blocking Errors</div><div class="kpi-value">${v.errors}</div></div>
      <div class="kpi-card"><div class="kpi-label">Drift Warnings</div><div class="kpi-value" style="color:${v.warnings ? "var(--warn)" : "var(--ok)"}">${v.warnings}</div></div>
      <div class="kpi-card"><div class="kpi-label">Recorded ADRs</div><div class="kpi-value">${bundle.decisions.length}</div></div>
    </div>

    <h3 style="margin:6px 0 10px;">Zero-Drift Validation Report</h3>
    <table class="data-table" style="margin-bottom:24px;">
      <thead><tr><th>Severity</th><th>Code</th><th>Scope</th><th>Message</th></tr></thead>
      <tbody>
        ${v.issues
          .map(
            (i) => `<tr>
            <td><span class="pill ${i.severity === "error" ? "pill-err" : i.severity === "warning" ? "pill-warn" : "pill-neutral"}">${i.severity.toUpperCase()}</span></td>
            <td class="mono">${esc(i.code)}</td>
            <td class="mono">${esc(i.scope)}</td>
            <td>${esc(i.message)}</td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>

    <h3 style="margin:6px 0 10px;">3D Mechanical Collision &amp; Clearance Check</h3>
    ${(() => {
      const col = bundle.assemblies[asmId]?.collisions;
      if (!col) return "";
      return `
        <div class="muted" style="font-size:12px;margin-bottom:8px;">
          Tolerance: <code>${col.tolerance_mm} mm</code> · Checked <strong>${col.checked_instances}</strong> real 3D meshes (<strong>${col.checked_pairs}</strong> pairs) ·
          <strong style="color:${col.hard_collisions > 0 ? "var(--err)" : "var(--ok)"}">${col.hard_collisions} unexpected collisions</strong> · ${col.intentional_contacts} intentional mates/gaskets.
          Toggle <strong>Collisions</strong> in the 3D Explorer toolbar to inspect overlap zones visually.
        </div>
        <table class="data-table" style="margin-bottom:24px;">
          <thead><tr><th>Status</th><th>Part A</th><th>Part B</th><th>Overlap Tris</th><th>Overlap BBox (mm)</th><th>Note</th></tr></thead>
          <tbody>
            ${col.pairs
              .map(
                (p) => `<tr>
                <td><span class="pill ${p.status === "collision" ? "pill-err" : "pill-warn"}">${p.status === "collision" ? "COLLISION" : "MATE/CONTACT"}</span></td>
                <td class="mono"><span class="part-link" data-jump="${p.a_part}">${esc(p.a_part)}</span></td>
                <td class="mono"><span class="part-link" data-jump="${p.b_part}">${esc(p.b_part)}</span></td>
                <td class="mono">${p.overlap_tris}</td>
                <td class="mono">${p.overlap_bbox.size.join("×")} @ [${p.overlap_bbox.center.join(",")}]</td>
                <td>${esc(p.note ?? "")}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      `;
    })()}

    <h3 style="margin:6px 0 10px;">Adhesive, Foam &amp; Gasket Stackup Tolerances</h3>
    <table class="data-table" style="margin-bottom:24px;">
      <thead><tr><th>Stackup</th><th>Step</th><th>Gap (mm)</th><th>Nominal (mm)</th><th>Compressed (mm)</th><th>Margin / Comp</th><th>Status</th></tr></thead>
      <tbody>
        ${(bundle.assemblies[asmId]?.stackups ?? [])
          .map(
            (st) => `<tr>
            <td><strong>${esc(st.name)}</strong><div class="mono muted" style="font-size:10px;">${st.layers.map((l) => `${l.part_id} (${l.nominal_mm}→${l.compressed_mm} mm)`).join(" + ")}</div></td>
            <td class="mono">${st.step ? `Step ${st.step}` : "—"}</td>
            <td class="mono">${st.available_gap_mm.toFixed(2)}</td>
            <td class="mono">${st.total_nominal_mm.toFixed(2)}</td>
            <td class="mono"><strong>${st.total_compressed_mm.toFixed(2)}</strong></td>
            <td class="mono">${st.compression_pct > 0 ? `${st.compression_pct}% compressed` : `+${st.clearance_mm.toFixed(2)} mm`}</td>
            <td><span class="pill ${st.ok ? "pill-ok" : "pill-err"}">${st.ok ? "✓ OK" : "✕ FAIL"}</span></td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>

    <h3 style="margin:6px 0 10px;">Hardware Decision Log (ADRs)</h3>
    ${bundle.decisions
      .map(
        (d) => `
      <div class="adr-card">
        <div class="adr-head">
          <div>
            <span class="pill pill-accent">${esc(d.id)}</span>
            <strong style="margin-left:6px;font-size:14px;">${esc(d.title)}</strong>
          </div>
          <span class="mono muted" style="font-size:11px;">${esc(d.date)} · ${esc(d.status)}</span>
        </div>
        <div style="margin-bottom:10px;">
          ${d.parts.map((pid) => `<span class="part-chip" data-jump="${pid}">${esc(pid)}</span>`).join("")}
        </div>
        <div class="md-body">${renderMarkdown(d.body_md)}</div>
      </div>`
      )
      .join("")}
  `;

  el.querySelectorAll("[data-jump]").forEach((chip) => {
    chip.addEventListener("click", () => jumpToPart(chip.dataset.jump));
  });
}

// Auto hot-reload via Server-Sent Events (reloads on PLM data, UI, or server restart)
(function setupHotReload() {
  let seenConnect = false;
  const connect = () => {
    const es = new EventSource("/api/events");
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "connected") {
          if (seenConnect) window.location.reload();
          seenConnect = true;
        } else if (msg.type === "bundle" || msg.type === "ui") {
          window.location.reload();
        }
      } catch {
        // ignore malformed event
      }
    };
    es.onerror = () => {
      es.close();
      setTimeout(connect, 1000);
    };
  };
  connect();
})();

init();
