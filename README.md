Pre order Piaf on : [livingmechanisms.com](https://livingmechanisms.com/)


# Piaf PLM

A hardware product lifecycle management (PLM) tool that keeps parts, assembly steps, wiring, prices and engineering decisions in Git. Edit JSON and Markdown, then inspect the result in a local 3D viewer.

The included [Piaf air quality monitor](examples/piaf/) has 28 parts, two assembly revisions and eight wiring harnesses. The example uses fictional orders, anonymous suppliers and rounded estimates. Its cost totals are illustrative.

## Explore the hardware

- [KiCad motherboard](examples/piaf/pcb/piaf_motherboard/) · [USB-C](examples/piaf/pcb/piaf_usbc/) · [Buttons](examples/piaf/pcb/piaf_buttons/) · [Panel](examples/piaf/pcb/piaf_panel/)
- [PCB generators](examples/piaf/pcb/) · [FreeCAD generator](examples/piaf/cad/build_piaf_cad.py) · [V13 STEP and STL files](examples/piaf/cad/exports/V13/)

See the [hardware guide](examples/piaf/README.md) for regeneration instructions, dependencies and prototype limitations. The hardware example is for local evaluation only.

## Run locally

Use Node.js 24 or later. No dependency installation or account is required.

```sh
node src/server.ts
```

Open [the explorer](http://127.0.0.1:4173). Select the motherboard in the 3D view, inspect its component list, then compare the V12 and V13 assemblies. The server watches local edits. Only open workspaces you trust.

## Try the command line

```sh
pnpm check
pnpm build
pnpm test
pnpm bom --qty 100
pnpm impact pcba_motherboard_v11
pnpm wiring
```

The build writes the bill of materials, assembly guide and viewer bundle to the workspace's ignored `dist/` directory. Edit the source files and rebuild to update these outputs.

## Create your own workspace

Set `PLM_ROOT` to your own directory, for example `PLM_ROOT=./my-product node src/server.ts`. Start with [the data schema](src/schema.ts).

- Store each part in `parts/<id>/part.json`. Reference local meshes relative to the part folder.
- Define assemblies in `assemblies/<id>/assembly.json`. Use a new part ID when a change would alter an existing hardware revision.
- Document design decisions in `decisions/`. Encode critical requirements as checks. For example, [the motherboard](examples/piaf/parts/pcba_motherboard_v11/part.json) checks resistor R1 against the panel BOM.
- Keep procurement data in `orders.json`. Review personal and supplier information before sharing a workspace.

## Prototype limits

The Piaf example contains detailed geometry and component information for inspection. It omits fabrication packages, supplier records and firmware. Its manifest verifies the two included CSV files only.

Run `pnpm collisions -- --tol 0.25` to inspect V13. The prototype has eight known clearance alerts around the midframe and zero hard collisions. The collision command and `pnpm verify` exit with a failure while these alerts remain. The tolerance simulation also flagged the diffuser foam seal (`diffuser_light_seal_eva`). This example is unsuitable for fabrication.

## Licensing

The [Apache 2.0 license](LICENSE) covers the PLM software. The [Piaf example](examples/piaf/LICENSE) is reserved for local evaluation. All rights to the example are reserved.
