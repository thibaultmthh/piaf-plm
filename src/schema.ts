// Zero-dependency strict TypeScript types + runtime validators for the AI-first PLM schema.
// Designed so Node v22.6+/v24+ runs natively with zero npm install required.

export type Currency = "CNY" | "EUR" | "USD";
export type PartKind = "cad_code" | "kicad_pcba" | "cots" | "consumable";
export type PartStatus = "concept" | "in_progress" | "locked" | "ordered" | "deprecated";

export interface PricingTier {
  qty: number;
  unit: number;
}

export type QuoteConfidence = "verified" | "quote" | "estimate";

export interface SupplierQuote {
  vendor: string;
  currency: Currency;
  tiers: PricingTier[];
  role?: "production" | "dev_proto";
  confidence?: QuoteConfidence;
  link?: string;
  sku?: string;
  search_query?: string;
  moq?: number;
  lead_time_days?: number;
  notes?: string;
}

export interface PrimitiveShape {
  shape: "box" | "cylinder";
  label?: string;
  /** [widthX, depthY, heightZ] for box; [radius, radius, height] for cylinder (FreeCAD mm frame) */
  size: [number, number, number];
  /** Center [x, y, z] in FreeCAD mm frame */
  center: [number, number, number];
  rotation?: [number, number, number];
  color?: string;
  opacity?: number;
  metalness?: number;
  roughness?: number;
}

export type ModelSource =
  | {
      type: "stl";
      path: string;
      color?: string;
      opacity?: number;
      metalness?: number;
      roughness?: number;
    }
  | ({
      type: "primitive";
    } & PrimitiveShape)
  | {
      type: "composite";
      color?: string;
      shapes: PrimitiveShape[];
    };
export type ConnectorGender = "receptacle" | "plug" | "pad" | "fpc";

export interface Connector {
  id: string;
  family: string;
  gender: ConnectorGender;
  pitch_mm?: number;
  /** Position [x, y, z] in FreeCAD mm frame */
  pos: [number, number, number];
  /** Unit vector direction wire exits the connector */
  exit_dir: [number, number, number];
  /** Straight housing/strain-relief length before wire can bend */
  plug_keepout_mm: number;
  /** Ordered pin net names (1-indexed: pins[0] is Pin 1) */
  pins: string[];
}

export type Producer =
  | {
      type: "cad_code";
      script: string;
      command?: string;
      step_path?: string;
      /** Dev / 3D-print / plate fab outputs for the same logical part */
      dev_outputs?: Record<string, string>;
    }
  | {
      type: "kicad_pcba";
      pcb_path?: string;
      bom_csv?: string;
      manifest_json?: string;
      step_path?: string;
      designator_regex?: string;
    };

export type InvariantRule =
  | {
      type: "kicad_bom_value";
      designator: string;
      expected_comment?: string;
      expected_lcsc?: string;
    }
  | {
      type: "file_exists";
      path: string;
    };

export interface Invariant {
  id: string;
  description: string;
  severity: "error" | "warning";
  rule?: InvariantRule;
}

export interface Part {
  id: string;
  name: string;
  kind: PartKind;
  category: string;
  rev?: string;
  status: PartStatus;
  mpn?: string;
  unit: string;
  mass_g?: number;
  material?: string;
  model?: ModelSource;
  producer?: Producer;
  pricing: SupplierQuote[];
  connectors: Connector[];
  invariants: Invariant[];
  meta?: Record<string, unknown>;
}

export interface BondingSpec {
  mode: "double_sided" | "single_sided";
  sticks_to: string;
  bonds_to?: string;
  presses_against?: string;
  notes?: string;
}

export interface AssemblyInstance {
  instance_id: string;
  part_id: string;
  label?: string;
  qty: number;
  transform?: {
    position: [number, number, number];
    rotation: [number, number, number];
  };
  /** Optional per-instance 3D shapes (ideal for tapes, adhesives, foams placed in specific strips/pads) */
  geometry?: PrimitiveShape[];
  /** Explicit bonding relationship (what is glued/stuck to what) */
  bonding?: BondingSpec;
  explode_vec: [number, number, number];
  color_override?: string;
  optional: boolean;
}

export interface AssemblyCheck {
  type: "visual" | "continuity" | "polarity" | "torque" | "clearance" | "firmware";
  desc: string;
  critical: boolean;
}

export interface AssemblyStep {
  step: number;
  id: string;
  title: string;
  phase: string;
  doc?: string;
  tools: string[];
  instances: AssemblyInstance[];
  checks: AssemblyCheck[];
}

export interface HarnessEndpoint {
  instance_id: string;
  connector_id: string;
}

export interface Harness {
  id: string;
  name: string;
  part_id?: string;
  kind: "wire" | "ribbon" | "coax";
  from: HarnessEndpoint;
  to: HarnessEndpoint;
  wiring: "1-to-1" | "reversed" | number[];
  length_mm: number;
  min_bend_radius_mm: number;
  diameter_mm?: number;
  ribbon_width_mm?: number;
  ribbon_thickness_mm?: number;
  color?: string;
  waypoints: [number, number, number][];
  optional: boolean;
}

export interface StackupLayer {
  part_id: string;
  label?: string;
  nominal_mm: number;
  compressed_mm: number;
}

export interface StackupSpec {
  id: string;
  name: string;
  step?: number;
  between: [string, string];
  available_gap_mm: number;
  require_compression: boolean;
  max_compression_pct?: number;
  layers: StackupLayer[];
}

export interface ClearanceAudit {
  tilt_slope: number;
  stroke_mm: number;
  margin_mm: number;
  moving_instances: string[];
  route_obstacle?: string;
  zones: { id: string; min: [number,number,number]; max: [number,number,number] }[];
}

export interface Assembly {
  clearance_audit?: ClearanceAudit;
  id: string;
  name: string;
  rev: string;
  status: "concept" | "in_progress" | "locked";
  description?: string;
  fx_rates: {
    CNY_TO_EUR: number;
    USD_TO_EUR: number;
  };
  steps: AssemblyStep[];
  harnesses: Harness[];
  stackups: StackupSpec[];
}

export interface Order {
  id: string;
  date: string;
  batch: string;
  vendor: string;
  status: "planned" | "ordered" | "shipped" | "received" | "skipped";
  currency: Currency;
  total_paid?: number;
  shipping_paid?: number;
  receipt?: string;
  notes?: string;
  items: Array<{
    part_id: string;
    qty: number;
    unit_price?: number;
  }>;
}

export interface DecisionRecord {
  id: string;
  title: string;
  date: string;
  status: string;
  parts: string[];
  file: string;
  body_md: string;
}

// --- Runtime validation helpers ---

function assert(cond: unknown, msg: string): asserts cond {
  if (!cond) throw new Error(msg);
}

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function isTuple3(v: unknown): v is [number, number, number] {
  return Array.isArray(v) && v.length === 3 && v.every((n) => typeof n === "number" && Number.isFinite(n));
}

const VALID_CURRENCIES = new Set(["CNY", "EUR", "USD"]);
const VALID_KINDS = new Set(["cad_code", "kicad_pcba", "cots", "consumable"]);
const VALID_STATUSES = new Set(["concept", "in_progress", "locked", "ordered", "deprecated"]);
const VALID_CHECK_TYPES = new Set(["visual", "continuity", "polarity", "torque", "clearance", "firmware"]);
const VALID_ORDER_STATUSES = new Set(["planned", "ordered", "shipped", "received", "skipped"]);

export function parsePart(raw: unknown): Part {
  assert(isObj(raw), "Part must be a JSON object");
  assert(typeof raw.id === "string" && /^[a-z0-9_]+$/.test(raw.id), `Invalid part.id: ${String(raw.id)}`);
  assert(typeof raw.name === "string" && raw.name.length > 0, "part.name is required");
  assert(typeof raw.kind === "string" && VALID_KINDS.has(raw.kind), `Invalid part.kind: ${String(raw.kind)}`);

  const status = raw.status ?? "concept";
  assert(typeof status === "string" && VALID_STATUSES.has(status), `Invalid part.status: ${String(status)}`);

  // Validate pricing
  const pricing: SupplierQuote[] = [];
  if (raw.pricing !== undefined) {
    assert(Array.isArray(raw.pricing), "part.pricing must be an array");
    for (const q of raw.pricing) {
      assert(isObj(q), "pricing entry must be an object");
      assert(typeof q.vendor === "string" && q.vendor.length > 0, "pricing.vendor is required");
      assert(typeof q.currency === "string" && VALID_CURRENCIES.has(q.currency), `Invalid currency: ${String(q.currency)}`);
      assert(Array.isArray(q.tiers) && q.tiers.length > 0, "pricing.tiers must be a non-empty array");
      const tiers: PricingTier[] = q.tiers.map((t) => {
        assert(isObj(t) && typeof t.qty === "number" && t.qty > 0 && typeof t.unit === "number" && t.unit >= 0, "Invalid pricing tier");
        return { qty: t.qty, unit: t.unit };
      });
      if (q.link !== undefined) {
        assert(typeof q.link === "string" && /^https?:\/\//.test(q.link), `Invalid pricing.link URL: ${String(q.link)}`);
      }
      if (q.role !== undefined) {
        assert(q.role === "production" || q.role === "dev_proto", `Invalid pricing.role: ${String(q.role)}`);
      }
      if (q.confidence !== undefined) {
        assert(
          q.confidence === "verified" || q.confidence === "quote" || q.confidence === "estimate",
          `Invalid pricing.confidence: ${String(q.confidence)}`
        );
      }
      pricing.push({
        vendor: q.vendor,
        currency: q.currency as Currency,
        tiers,
        role: q.role as "production" | "dev_proto" | undefined,
        confidence: q.confidence as QuoteConfidence | undefined,
        link: q.link as string | undefined,
        sku: typeof q.sku === "string" ? q.sku : undefined,
        search_query: typeof q.search_query === "string" ? q.search_query : undefined,
        moq: typeof q.moq === "number" ? q.moq : undefined,
        lead_time_days: typeof q.lead_time_days === "number" ? q.lead_time_days : undefined,
        notes: typeof q.notes === "string" ? q.notes : undefined,
      });
    }
  }

  // Validate model
  let model: ModelSource | undefined;
  if (raw.model !== undefined) {
    assert(isObj(raw.model), "part.model must be an object");
    if (raw.model.type === "stl") {
      assert(typeof raw.model.path === "string" && raw.model.path.length > 0, "model.path required for stl");
      model = {
        type: "stl",
        path: raw.model.path,
        color: typeof raw.model.color === "string" ? raw.model.color : undefined,
        opacity: typeof raw.model.opacity === "number" ? raw.model.opacity : undefined,
        metalness: typeof raw.model.metalness === "number" ? raw.model.metalness : undefined,
        roughness: typeof raw.model.roughness === "number" ? raw.model.roughness : undefined,
      };
    } else if (raw.model.type === "primitive") {
      assert(raw.model.shape === "box" || raw.model.shape === "cylinder", "model.shape must be box or cylinder");
      assert(isTuple3(raw.model.size), "model.size must be [x, y, z]");
      assert(isTuple3(raw.model.center), "model.center must be [x, y, z]");
      model = {
        type: "primitive",
        shape: raw.model.shape,
        size: raw.model.size,
        center: raw.model.center,
        rotation: isTuple3(raw.model.rotation) ? raw.model.rotation : undefined,
        color: typeof raw.model.color === "string" ? raw.model.color : undefined,
        opacity: typeof raw.model.opacity === "number" ? raw.model.opacity : undefined,
        metalness: typeof raw.model.metalness === "number" ? raw.model.metalness : undefined,
        roughness: typeof raw.model.roughness === "number" ? raw.model.roughness : undefined,
      };
    } else if (raw.model.type === "composite") {
      assert(Array.isArray(raw.model.shapes) && raw.model.shapes.length > 0, "composite model requires shapes[]");
      const shapes: PrimitiveShape[] = raw.model.shapes.map((sh) => {
        assert(isObj(sh) && (sh.shape === "box" || sh.shape === "cylinder"), "composite shape must be box or cylinder");
        assert(isTuple3(sh.size) && isTuple3(sh.center), "composite shape requires size and center");
        return {
          shape: sh.shape,
          label: typeof sh.label === "string" ? sh.label : undefined,
          size: sh.size,
          center: sh.center,
          rotation: isTuple3(sh.rotation) ? sh.rotation : undefined,
          color: typeof sh.color === "string" ? sh.color : undefined,
          opacity: typeof sh.opacity === "number" ? sh.opacity : undefined,
          metalness: typeof sh.metalness === "number" ? sh.metalness : undefined,
          roughness: typeof sh.roughness === "number" ? sh.roughness : undefined,
        };
      });
      model = {
        type: "composite",
        color: typeof raw.model.color === "string" ? raw.model.color : shapes[0]?.color,
        shapes,
      };
    } else {
      throw new Error(`Invalid model.type: ${String(raw.model.type)}`);
    }
  }

  // Validate producer
  let producer: Producer | undefined;
  if (raw.producer !== undefined) {
    assert(isObj(raw.producer), "part.producer must be an object");
    if (raw.producer.type === "cad_code") {
      assert(typeof raw.producer.script === "string", "producer.script required");
      let dev_outputs: Record<string, string> | undefined;
      if (isObj(raw.producer.dev_outputs)) {
        dev_outputs = {};
        for (const [k, v] of Object.entries(raw.producer.dev_outputs)) {
          if (typeof v === "string") dev_outputs[k] = v;
        }
      }
      producer = {
        type: "cad_code",
        script: raw.producer.script,
        command: typeof raw.producer.command === "string" ? raw.producer.command : undefined,
        step_path: typeof raw.producer.step_path === "string" ? raw.producer.step_path : undefined,
        dev_outputs,
      };
    } else if (raw.producer.type === "kicad_pcba") {
      assert(typeof raw.producer.pcb_path === "string" || typeof raw.producer.bom_csv === "string", "Expected pcb_path or bom_csv");
      producer = {
        type: "kicad_pcba",
        pcb_path: typeof raw.producer.pcb_path === "string" ? raw.producer.pcb_path : undefined,
        bom_csv: typeof raw.producer.bom_csv === "string" ? raw.producer.bom_csv : undefined,
        manifest_json: typeof raw.producer.manifest_json === "string" ? raw.producer.manifest_json : undefined,
        step_path: typeof raw.producer.step_path === "string" ? raw.producer.step_path : undefined,
        designator_regex: typeof raw.producer.designator_regex === "string" ? raw.producer.designator_regex : undefined,
      };
    } else {
      throw new Error(`Invalid producer.type: ${String(raw.producer.type)}`);
    }
  }

  // Validate invariants
  const invariants: Invariant[] = [];
  if (raw.invariants !== undefined) {
    assert(Array.isArray(raw.invariants), "part.invariants must be an array");
    for (const inv of raw.invariants) {
      assert(isObj(inv) && typeof inv.id === "string" && typeof inv.description === "string", "Invalid invariant");
      invariants.push({
        id: inv.id,
        description: inv.description,
        severity: inv.severity === "warning" ? "warning" : "error",
        rule: isObj(inv.rule) ? (inv.rule as InvariantRule) : undefined,
      });
    }
  }

  // Validate connectors
  const connectors: Connector[] = [];
  if (raw.connectors !== undefined) {
    assert(Array.isArray(raw.connectors), "part.connectors must be an array");
    for (const c of raw.connectors) {
      assert(isObj(c) && typeof c.id === "string" && typeof c.family === "string", "Invalid connector");
      assert(isTuple3(c.pos) && isTuple3(c.exit_dir), `Connector ${c.id} requires pos and exit_dir`);
      assert(Array.isArray(c.pins) && c.pins.length > 0, `Connector ${c.id} requires pins[]`);
      const g = c.gender === "plug" || c.gender === "pad" || c.gender === "fpc" ? c.gender : "receptacle";
      connectors.push({
        id: c.id,
        family: c.family,
        gender: g,
        pitch_mm: typeof c.pitch_mm === "number" ? c.pitch_mm : undefined,
        pos: c.pos,
        exit_dir: c.exit_dir,
        plug_keepout_mm: typeof c.plug_keepout_mm === "number" ? c.plug_keepout_mm : 5.0,
        pins: c.pins.map(String),
      });
    }
  }

  return {
    id: raw.id,
    name: raw.name,
    kind: raw.kind as PartKind,
    category: typeof raw.category === "string" ? raw.category : "general",
    rev: typeof raw.rev === "string" ? raw.rev : undefined,
    status: status as PartStatus,
    mpn: typeof raw.mpn === "string" ? raw.mpn : undefined,
    unit: typeof raw.unit === "string" ? raw.unit : "pcs",
    mass_g: typeof raw.mass_g === "number" ? raw.mass_g : undefined,
    material: typeof raw.material === "string" ? raw.material : undefined,
    model,
    producer,
    pricing,
    connectors,
    invariants,
    meta: isObj(raw.meta) ? raw.meta : undefined,
  };
}

export function parseAssembly(raw: unknown): Assembly {
  assert(isObj(raw), "Assembly must be a JSON object");
  assert(typeof raw.id === "string" && /^[a-z0-9_]+$/.test(raw.id), `Invalid assembly.id: ${String(raw.id)}`);
  assert(typeof raw.name === "string" && raw.name.length > 0, "assembly.name is required");
  assert(typeof raw.rev === "string" && raw.rev.length > 0, "assembly.rev is required");
  assert(Array.isArray(raw.steps) && raw.steps.length > 0, "assembly.steps must be non-empty");

  const fxRaw = isObj(raw.fx_rates) ? raw.fx_rates : {};
  const fx_rates = {
    CNY_TO_EUR: typeof fxRaw.CNY_TO_EUR === "number" ? fxRaw.CNY_TO_EUR : 0.128,
    USD_TO_EUR: typeof fxRaw.USD_TO_EUR === "number" ? fxRaw.USD_TO_EUR : 0.92,
  };

  const steps: AssemblyStep[] = raw.steps.map((s) => {
    assert(isObj(s), "Step must be an object");
    assert(typeof s.step === "number" && Number.isInteger(s.step) && s.step > 0, "step number must be positive integer");
    assert(typeof s.id === "string" && /^[a-z0-9_]+$/.test(s.id), `Invalid step.id: ${String(s.id)}`);
    assert(typeof s.title === "string" && s.title.length > 0, "step.title is required");
    assert(Array.isArray(s.instances) && s.instances.length > 0, `Step ${s.id} must have instances`);

    const instances: AssemblyInstance[] = s.instances.map((inst) => {
      assert(isObj(inst), "instance must be an object");
      assert(typeof inst.instance_id === "string" && inst.instance_id.length > 0, "instance_id required");
      assert(typeof inst.part_id === "string" && inst.part_id.length > 0, "part_id required");
      let transform: AssemblyInstance["transform"];
      if (isObj(inst.transform)) {
        transform = {
          position: isTuple3(inst.transform.position) ? inst.transform.position : [0, 0, 0],
          rotation: isTuple3(inst.transform.rotation) ? inst.transform.rotation : [0, 0, 0],
        };
      }
      let geometry: PrimitiveShape[] | undefined;
      if (Array.isArray(inst.geometry)) {
        geometry = inst.geometry.map((sh) => {
          assert(isObj(sh) && (sh.shape === "box" || sh.shape === "cylinder"), "instance geometry shape must be box or cylinder");
          assert(isTuple3(sh.size) && isTuple3(sh.center), "instance geometry requires size and center");
          return {
            shape: sh.shape,
            label: typeof sh.label === "string" ? sh.label : undefined,
            size: sh.size,
            center: sh.center,
            rotation: isTuple3(sh.rotation) ? sh.rotation : undefined,
            color: typeof sh.color === "string" ? sh.color : undefined,
            opacity: typeof sh.opacity === "number" ? sh.opacity : undefined,
            metalness: typeof sh.metalness === "number" ? sh.metalness : undefined,
            roughness: typeof sh.roughness === "number" ? sh.roughness : undefined,
          };
        });
      }
      let bonding: BondingSpec | undefined;
      if (isObj(inst.bonding)) {
        assert(inst.bonding.mode === "double_sided" || inst.bonding.mode === "single_sided", "bonding.mode invalid");
        assert(typeof inst.bonding.sticks_to === "string", "bonding.sticks_to required");
        bonding = {
          mode: inst.bonding.mode,
          sticks_to: inst.bonding.sticks_to,
          bonds_to: typeof inst.bonding.bonds_to === "string" ? inst.bonding.bonds_to : undefined,
          presses_against: typeof inst.bonding.presses_against === "string" ? inst.bonding.presses_against : undefined,
          notes: typeof inst.bonding.notes === "string" ? inst.bonding.notes : undefined,
        };
      }
      return {
        instance_id: inst.instance_id,
        part_id: inst.part_id,
        label: typeof inst.label === "string" ? inst.label : undefined,
        qty: typeof inst.qty === "number" && inst.qty > 0 ? inst.qty : 1,
        transform,
        geometry,
        bonding,
        explode_vec: isTuple3(inst.explode_vec) ? inst.explode_vec : [0, 0, 0],
        color_override: typeof inst.color_override === "string" ? inst.color_override : undefined,
        optional: Boolean(inst.optional),
      };
    });

    const checks: AssemblyCheck[] = [];
    if (Array.isArray(s.checks)) {
      for (const c of s.checks) {
        assert(isObj(c) && typeof c.type === "string" && VALID_CHECK_TYPES.has(c.type) && typeof c.desc === "string", "Invalid check");
        checks.push({
          type: c.type as AssemblyCheck["type"],
          desc: c.desc,
          critical: Boolean(c.critical),
        });
      }
    }

    return {
      step: s.step,
      id: s.id,
      title: s.title,
      phase: typeof s.phase === "string" ? s.phase : "General",
      doc: typeof s.doc === "string" ? s.doc : undefined,
      tools: Array.isArray(s.tools) ? s.tools.map(String) : [],
      instances,
      checks,
    };
  });

  const harnesses: Harness[] = [];
  if (Array.isArray(raw.harnesses)) {
    for (const h of raw.harnesses) {
      assert(isObj(h) && typeof h.id === "string" && typeof h.name === "string", "Invalid harness");
      assert(isObj(h.from) && typeof h.from.instance_id === "string" && typeof h.from.connector_id === "string", `Harness ${h.id} invalid from`);
      assert(isObj(h.to) && typeof h.to.instance_id === "string" && typeof h.to.connector_id === "string", `Harness ${h.id} invalid to`);
      assert(typeof h.length_mm === "number" && h.length_mm > 0, `Harness ${h.id} requires length_mm`);
      const kind = h.kind === "ribbon" || h.kind === "coax" ? h.kind : "wire";
      const wiring =
        h.wiring === "1-to-1" || h.wiring === "reversed"
          ? h.wiring
          : Array.isArray(h.wiring) && h.wiring.every((n) => typeof n === "number")
          ? (h.wiring as number[])
          : "1-to-1";
      const waypoints: [number, number, number][] = Array.isArray(h.waypoints)
        ? h.waypoints.filter(isTuple3)
        : [];
      harnesses.push({
        id: h.id,
        name: h.name,
        part_id: typeof h.part_id === "string" ? h.part_id : undefined,
        kind,
        from: { instance_id: h.from.instance_id, connector_id: h.from.connector_id },
        to: { instance_id: h.to.instance_id, connector_id: h.to.connector_id },
        wiring,
        length_mm: h.length_mm,
        min_bend_radius_mm: typeof h.min_bend_radius_mm === "number" ? h.min_bend_radius_mm : 5.0,
        diameter_mm: typeof h.diameter_mm === "number" ? h.diameter_mm : undefined,
        ribbon_width_mm: typeof h.ribbon_width_mm === "number" ? h.ribbon_width_mm : undefined,
        ribbon_thickness_mm: typeof h.ribbon_thickness_mm === "number" ? h.ribbon_thickness_mm : undefined,
        color: typeof h.color === "string" ? h.color : undefined,
        waypoints,
        optional: Boolean(h.optional),
      });
    }
  }

  const stackups: StackupSpec[] = [];
  if (Array.isArray(raw.stackups)) {
    for (const st of raw.stackups) {
      assert(isObj(st) && typeof st.id === "string" && typeof st.name === "string", "Invalid stackup");
      assert(typeof st.available_gap_mm === "number" && st.available_gap_mm > 0, `Stackup ${st.id} requires available_gap_mm`);
      assert(Array.isArray(st.between) && st.between.length === 2, `Stackup ${st.id} requires between: [partA, partB]`);
      assert(Array.isArray(st.layers) && st.layers.length > 0, `Stackup ${st.id} requires layers[]`);
      stackups.push({
        id: st.id,
        name: st.name,
        step: typeof st.step === "number" ? st.step : undefined,
        between: [String(st.between[0]), String(st.between[1])],
        available_gap_mm: st.available_gap_mm,
        require_compression: Boolean(st.require_compression),
        max_compression_pct: typeof st.max_compression_pct === "number" ? st.max_compression_pct : undefined,
        layers: st.layers.map((ly) => {
          assert(isObj(ly) && typeof ly.part_id === "string" && typeof ly.nominal_mm === "number" && typeof ly.compressed_mm === "number", `Invalid layer in stackup ${st.id}`);
          return {
            part_id: ly.part_id,
            label: typeof ly.label === "string" ? ly.label : undefined,
            nominal_mm: ly.nominal_mm,
            compressed_mm: ly.compressed_mm,
          };
        }),
      });
    }
  }

  let clearance_audit: ClearanceAudit | undefined;
  const audit = raw.clearance_audit;
  if (audit !== undefined) {
    assert(isObj(audit), "Invalid clearance audit");
    for (const n of [audit.tilt_slope, audit.stroke_mm, audit.margin_mm])
      assert(typeof n === "number" && Number.isFinite(n) && n >= 0, "Invalid clearance tilt, margin or stroke");
    const instances = steps.flatMap(s => s.instances);
    assert(Array.isArray(audit.moving_instances) && audit.moving_instances.length > 0 &&
      audit.moving_instances.every(id => instances.some(i => i.instance_id === id)), "Invalid clearance moving instances");
    assert(audit.route_obstacle === undefined || audit.moving_instances.includes(audit.route_obstacle), "Invalid clearance route obstacle");
    assert(Array.isArray(audit.zones) && audit.zones.length > 0, "Missing clearance zones");
    const ids = new Set<string>();
    for (const zone of audit.zones) {
      assert(isObj(zone) && typeof zone.id === "string" && zone.id.length > 0 && !ids.has(zone.id), "Invalid or duplicate clearance zone");
      ids.add(zone.id);
      const {min,max} = zone;
      assert(Array.isArray(min) && Array.isArray(max) && min.length === 3 && max.length === 3 &&
        min.every((v,i) => Number.isFinite(v) && Number.isFinite(max[i]) && v < max[i]), "Invalid clearance bounds: " + zone.id);
    }
    clearance_audit = audit as unknown as ClearanceAudit;
  }

  const status = raw.status === "concept" || raw.status === "locked" ? raw.status : "in_progress";
  return {
    id: raw.id,
    name: raw.name,
    rev: raw.rev,
    status,
    description: typeof raw.description === "string" ? raw.description : undefined,
    fx_rates,
    steps,
    harnesses,
    stackups,
    clearance_audit,
  };
}

export function parseOrdersFile(raw: unknown): Order[] {
  assert(isObj(raw) && Array.isArray(raw.orders), "orders.json must contain an orders array");
  return raw.orders.map((o) => {
    assert(isObj(o), "order must be an object");
    assert(typeof o.id === "string" && typeof o.date === "string" && typeof o.batch === "string" && typeof o.vendor === "string", "Invalid order fields");
    assert(typeof o.status === "string" && VALID_ORDER_STATUSES.has(o.status), `Invalid order status: ${String(o.status)}`);
    const currency = typeof o.currency === "string" && VALID_CURRENCIES.has(o.currency) ? (o.currency as Currency) : "CNY";
    assert(Array.isArray(o.items) && o.items.length > 0, `Order ${o.id} must have items`);
    return {
      id: o.id,
      date: o.date,
      batch: o.batch,
      vendor: o.vendor,
      status: o.status as Order["status"],
      currency,
      total_paid: typeof o.total_paid === "number" ? o.total_paid : undefined,
      shipping_paid: typeof o.shipping_paid === "number" ? o.shipping_paid : undefined,
      receipt: typeof o.receipt === "string" ? o.receipt : undefined,
      notes: typeof o.notes === "string" ? o.notes : undefined,
      items: o.items.map((it) => {
        assert(isObj(it) && typeof it.part_id === "string" && typeof it.qty === "number" && it.qty > 0, `Invalid item in order ${o.id}`);
        return {
          part_id: it.part_id,
          qty: it.qty,
          unit_price: typeof it.unit_price === "number" ? it.unit_price : undefined,
        };
      }),
    };
  });
}
