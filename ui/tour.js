import { Viewport3D } from "./viewport3d.js";

const parts = [
  { id: "eink_gdey0426t82", name: "E-Ink display", spec: "4.26″ diagonal · 800 × 480 px",
    text: "The active area measures 92.8 × 55.68 mm. The panel reflects ambient light and keeps the last reading visible between refreshes.", yaw: -.12, pitch: .28, distance: 187 },
  { id: "diffuser_pmma_v13", name: "LED bar", spec: "20 RGB LEDs · 4.5 mm pitch",
    text: "The LEDs sit along the top of the motherboard. The highlighted strip is the 1.8 mm opal acrylic diffuser that blends their light.", yaw: .35, pitch: .85, distance: 177 },
  { id: "als_qwiic_veml7700", name: "Lux sensor", spec: "VEML7700 · Optional module",
    text: "This sensor measures ambient light in lux so Piaf can adapt the brightness of the LED bar to the room.", yaw: 2.65, pitch: .65, distance: 90 },
  { id: "sen66_sensor", name: "SEN66", spec: "Sensirion SEN66-SIN-T",
    text: "The air sensor measures CO₂, airborne particles, temperature and relative humidity. It also reports VOC and NOₓ indices.", yaw: 3.55, pitch: .35, distance: 128 },
  { id: "speaker_8r_1w", name: "Speaker", spec: "8 Ω · 1 W · 25 × 20 × 4 mm",
    text: "A shallow speaker turns the amplifier’s signal into audible alerts. Rotate the model to see how its thin housing fits behind the display.", yaw: 2.78, pitch: .12, distance: 90 }
];
const $ = selector => document.querySelector(selector);
const canvas = $("canvas");
const intro = $("article p").textContent;
const reduced = matchMedia("(prefers-reduced-motion: reduce)");

// Anchor pins to rendered mesh bounds, including the assembly placement offset.
class TourView extends Viewport3D {
  _uploadGeometry(key, geo) {
    super._uploadGeometry(key, geo);
    const part = parts.find(p => key === p.id || key === p.id + "__2");
    if (!part) return;
    const min = [Infinity, Infinity, Infinity], max = min.map(x => -x);
    geo.positions.forEach((v, i) => {
      const axis = i % 3;
      min[axis] = Math.min(min[axis], v);
      max[axis] = Math.max(max[axis], v);
    });
    part.center = min.map((v, i) => (v + max[i]) / 2);
  }
}

async function start() {
  const view = new TourView(canvas, hit => {
    const part = parts.find(p => p.id === hit?.part_id);
    if (part) select(part);
  });
  view.ink = true;
  const bundle = window.tourBundle ?? await (await fetch("/api/bundle")).json();
  await view.loadBundle(bundle, "piaf_v13");
  let active, frame, spinning = false;
  function stop() {
    cancelAnimationFrame(frame);
    spinning = false;
    $("#spin").textContent = "▶ Rotate";
    $("#spin").setAttribute("aria-pressed", "false");
  }
  function spin() {
    if (spinning) return stop();
    stop();
    spinning = true;
    $("#spin").textContent = "Ⅱ Pause";
    $("#spin").setAttribute("aria-pressed", "true");
    let last = performance.now();
    function tick(now) {
      view.yaw += Math.min(now - last, 100) * .00028;
      last = now;
      view.render();
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
  }
  function select(part, instant = false) {
    stop();
    active = part;
    view.selectedPartId = part?.id ?? null;
    $("#counter").textContent = part ? "0" + (parts.indexOf(part) + 1) + " / 05" : "Piaf / V13";
    $("h1").textContent = part?.name ?? "Inside Piaf";
    $("article p").textContent = part?.text ?? intro;
    $("#spec").textContent = part?.spec ?? "";
    for (const p of parts) {
      p.pin.hidden = p.line.hidden = !!part;
      p.row.setAttribute("aria-pressed", String(p === part));
    }
    const from = [view.yaw, view.pitch, view.dist, ...view.target];
    const delta = (part?.yaw ?? .52) - view.yaw;
    const aspect = canvas.clientWidth / canvas.clientHeight;
    const to = [view.yaw + Math.atan2(Math.sin(delta), Math.cos(delta)), part?.pitch ?? .5,
      (part?.distance ?? 222) / Math.min(1, aspect), ...(part?.center ?? [0,0,0])];
    const start = performance.now();
    function move(now) {
      const t = instant || reduced.matches ? 1 : Math.min(1, (now - start) / 740);
      const values = from.map((v,i) => v + (to[i] - v) * t*t*(3-2*t));
      [view.yaw, view.pitch, view.dist, ...view.target] = values;
      view.render();
      if (t < 1) frame = requestAnimationFrame(move);
    }
    move(start);
  }

  for (const [i,p] of parts.entries()) {
    const inst = view.instances.find(item => item.part_id === p.id);
    if (!inst || !p.center) throw Error("Missing geometry for " + p.name);
    p.center = p.center.map((v,k) => v + inst.baseOffset[k]);
    p.pin = document.createElement("button");
    p.pin.textContent = i + 1;
    p.pin.title = p.name;
    p.pin.setAttribute("aria-label", p.name);
    p.row = document.createElement("button");
    p.row.innerHTML = "<small>0" + (i+1) + "</small>" + p.name;
    p.pin.onclick = p.row.onclick = () => select(p);
    p.line = document.createElement("i");
    $("#pins").append(p.line,p.pin);
    $("nav").append(p.row);
  }
  view.onRender = matrix => {
    if (active) return;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    const gap = width < 500 ? 42 : 48;
    const placed = [];
    for (const {center:[x,y,z],pin,line} of parts) {
      const clip = r => matrix[r]*x + matrix[r+4]*y + matrix[r+8]*z + matrix[r+12];
      const w = clip(3);
      const u = width * (.5 + .5*clip(0)/w);
      const v = height * (.5 - .5*clip(1)/w);
      pin.hidden = line.hidden = w <= 0 || u < 0 || u > width || v < 0 || v > height;
      if (pin.hidden) continue;
      let left = Math.max(gap/2, Math.min(width-gap/2, u));
      let top = Math.max(gap/2, Math.min(height-gap/2, v));
      // Prefer the anchor. Search nearby rings only when another pin covers it.
      search: for (let r = 0; r <= 3; r++) {
        for (let j = 0; j < 8; j++) {
          const a = left + gap*r*Math.cos(j*Math.PI/4);
          const b = top + gap*r*Math.sin(j*Math.PI/4);
          if (a < gap/2 || b < gap/2 || a > width-gap/2 || b > height-gap/2) continue;
          if (placed.some(([px,py]) => Math.hypot(px-a,py-b) < gap-1)) continue;
          left = a;
          top = b;
          break search;
        }
      }
      placed.push([left,top]);
      pin.style.left = left + "px";
      pin.style.top = top + "px";
      line.style.left = u + "px";
      line.style.top = v + "px";
      line.style.width = Math.hypot(left-u,top-v) + "px";
      line.style.transform = "rotate(" + Math.atan2(top-v,left-u) + "rad)";
    }
  };
  // Keep the enclosure as a faint silhouette without obscuring internal parts.
  view.opacityFor = inst => !active ? undefined : inst.part_id === active.id ? 1 : inst.isShell ? .065 : 0;
  $("#spin").onclick = spin;
  $("#reset").onclick = () => select(null);
  for (const [id, factor] of [["in",.8],["out",1.25]]) {
    $("#" + id).onclick = () => {
      stop();
      view.dist = Math.max(70, Math.min(600, view.dist * factor));
      view.render();
    };
  }
  canvas.addEventListener("pointerdown", stop);
  canvas.addEventListener("wheel", stop, { passive:true });
  document.addEventListener("keydown", e => { if (e.key === "Escape") select(null); });
  select(null, true);
  if (!reduced.matches) spin();
  $("#status").remove();
}
start().catch(error => {
  console.error(error);
  $("#status").textContent = "Could not load V13. Check WebGL2 and the PLM server, then reload.";
});
