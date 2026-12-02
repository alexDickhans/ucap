# uCap v1 mechanical reference

Drawings and design notes for anything built around the uCap v1 board:
enclosures, mounts, brackets and cable routing. Everything is taken from
`ucap/ucap.kicad_pcb`. Part heights come from KiCad's 3D models.

| File | What it covers |
| --- | --- |
| [dimensions.md](dimensions.md) | Every hole, connector and key part: position, size, height (generated) |
| [enclosure.md](enclosure.md) | Envelope, mounting, standoffs, openings, cable room |
| [connectors.md](connectors.md) | Each connector: where, which way it mates, pin 1, pinout, clearance |
| [sensors.md](sensors.md) | Mechanical rules for the capacitance electrode, magnetometer and ToF imagers |
| [tools/make_drawings.py](tools/make_drawings.py) | Regenerates the drawings and `dimensions.md` from the PCB |

## Coordinate system

Millimetres. The origin (0, 0) is the **lower-left corner** of the board's
bounding box in the top view. +X runs right, and +Y runs toward the USB-C
edge. The bottom view is drawn as seen from below, so it is mirrored left to
right. The origin is then at its lower **right**.

## Key numbers

| | |
| --- | --- |
| Board | **24.89 × 24.38 mm**, 1.6 mm thick, R2.0 corners |
| Mounting holes | 2 × Ø2.2 (M2), at (15.49, 2.79) and (22.10, 2.79), 6.60 apart |
| H1 (right hole) | **Capacitance sense electrode, not ground** (see [sensors.md](sensors.md)) |
| H2 (left hole) | Ground |
| Tallest top part | JST SH sockets J3–J6, 4.32 mm, **vertical** (cables plug in from above) |
| Tallest bottom part | JST SH socket J2 (SWD), 4.32 mm, vertical (plug from below); next is L1 at 2.00 mm |
| Parts envelope | 10.24 mm (4.32 + 1.6 + 4.32), before cables |
| USB-C (J1) | Top side, opens through the +Y edge. Lip 0.67 mm past the edge. Height not modelled (~3.2 mm typical, verify) |

## Drawings

Top view: outline, holes, connectors, pin 1, plug directions, and the USB-C plug zone.

![uCap v1 top view](img/top.svg)

Bottom view (seen from below): SWD socket, BOOT0 jumper spot, test pads.

![uCap v1 bottom view](img/bottom.svg)

Side elevation: board thickness, part heights, cable clearance zones.

![uCap v1 side elevation](img/side.svg)

## What is measured and what is estimated

- **From the PCB file (exact):** outline, corner radii, hole positions and
  sizes, pad positions, part courtyards, pin 1, board thickness.
- **From KiCad 3D models (bounding boxes):** part heights in
  [dimensions.md](dimensions.md). The QFN-48 uses KiCad's model for the same
  7 × 7 mm body with a different pad size.
- **Estimated, verify before relying on them:**
  - the USB-C receptacle height (KiCad has no model for the Molex
    105450-0101)
  - the room a plugged-in JST SH cable needs
  - the USB-C plug overmold zone, which uses the USB Type-C plug overmold
    envelope (12.35 × 6.5 mm)

## Regenerating

After changing the layout:

```bash
python3 docs/mechanical/tools/make_drawings.py
```

This rewrites `img/*.svg` and `dimensions.md` (standard library only).
Heights are a table at the top of the script. If you change a tall part,
re-measure it, for example by exporting a GLB with
`kicad-cli pcb export glb` and reading the part's bounding box.
