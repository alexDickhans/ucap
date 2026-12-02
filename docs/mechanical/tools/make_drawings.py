#!/usr/bin/env python3
"""Generate uCap v1 mechanical drawings from the KiCad layout.

    python3 docs/mechanical/tools/make_drawings.py

Reads ucap/ucap.kicad_pcb and writes, under docs/mechanical/:
    img/top.svg       top view: outline, holes, connectors, keep-outs
    img/bottom.svg    bottom view (as seen from below, mirrored)
    img/side.svg      side elevation: board, part heights, plug clearances
    dimensions.md     table of every feature's position and size

Coordinates in the drawings and tables: millimetres, origin at the
lower-left corner of the board's bounding box in the top view, +X right,
+Y toward the USB edge. Standard library only.

Heights are not in the PCB file. They come from KiCad's 3D models
(kicad-cli 10.0.7 `pcb export glb`, bounding boxes per part) and are listed
in HEIGHTS below; re-measure them if parts change.
"""

from __future__ import annotations

import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
PCB = ROOT / 'ucap' / 'ucap.kicad_pcb'
OUT = ROOT / 'docs' / 'mechanical'

# Part heights above the surface they sit on (mm), from KiCad 3D models.
HEIGHTS = {
    'J3': 4.32, 'J4': 4.32, 'J5': 4.32, 'J6': 4.32,   # JST SH BM04B-SRSS-TB, vertical
    'J2': 4.32,                                        # JST SH BM03B-SRSS-TB, vertical (bottom)
    'L1': 2.00,                                        # inductor, bottom
    'D1': 1.10,                                        # 0805 LED
    'U1': 0.90,                                        # QFN-48 7x7 (substituted model, same body)
}
TOP_OTHER_MAX = 1.60      # every other top-side part
BOTTOM_OTHER_MAX = 1.55   # every other bottom-side part
USB_EST = 3.2             # J1 has no KiCad 3D model; typical top-mount USB-C. VERIFY.
JST_CABLE_ZONE = 10.0     # estimated clearance above a vertical JST SH for plug + cable bend
USBC_OVERMOLD = (12.35, 6.5)  # USB Type-C plug overmold envelope, width x thickness

LABELS = {
    'J1': 'USB-C', 'J2': 'SWD', 'J3': 'I2C 0 (mag)', 'J4': 'I2C 1 (ToF 0)',
    'J5': 'I2C 2 (ToF 1)', 'J6': 'I2C 3 (ToF 2)', 'H1': 'H1 sense electrode',
    'H2': 'H2 GND', 'D1': 'STAT LED', 'U1': 'MCU', 'L1': 'L1', 'R10': 'R10 BOOT0',
    'TP4': 'TP4 3V3', 'TP3': 'TP3 GND', 'U3': 'U3 buck', 'U2': 'U2 ESD',
}

# --------------------------------------------------------------------------
# KiCad s-expression parsing


def parse(text):
    tok = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack = [[]]
    for t in tok:
        if t == '(':
            stack.append([])
        elif t == ')':
            x = stack.pop()
            stack[-1].append(x)
        else:
            stack[-1].append(t[1:-1] if t.startswith('"') else t)
    return stack[0][0]


def find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def first(node, key):
    r = find(node, key)
    return r[0] if r else None


def load():
    pcb = parse(PCB.read_text())
    thickness = float(first(first(pcb, 'general'), 'thickness')[1])
    pts = []
    for kind in ('gr_line', 'gr_arc'):
        for g in find(pcb, kind):
            if first(g, 'layer')[1] == 'Edge.Cuts':
                for k in ('start', 'mid', 'end'):
                    n = first(g, k)
                    if n:
                        pts.append((float(n[1]), float(n[2])))
    xmin, xmax = min(p[0] for p in pts), max(p[0] for p in pts)
    ymin, ymax = min(p[1] for p in pts), max(p[1] for p in pts)
    radius = None
    for g in find(pcb, 'gr_arc'):
        if first(g, 'layer')[1] == 'Edge.Cuts':
            (x1, y1), (x2, y2), (x3, y3) = [(float(first(g, k)[1]), float(first(g, k)[2])) for k in ('start', 'mid', 'end')]
            d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
            ux = ((x1**2 + y1**2) * (y2 - y3) + (x2**2 + y2**2) * (y3 - y1) + (x3**2 + y3**2) * (y1 - y2)) / d
            uy = ((x1**2 + y1**2) * (x3 - x2) + (x2**2 + y2**2) * (x1 - x3) + (x3**2 + y3**2) * (x2 - x1)) / d
            radius = math.hypot(x1 - ux, y1 - uy)
            break

    def to_board(x, y):  # KiCad (y down) -> drawing coordinates (origin lower-left, y up)
        return x - xmin, ymax - y

    parts = {}
    for fp in find(pcb, 'footprint'):
        ref = next(p[2] for p in find(fp, 'property') if p[1] == 'Reference')
        val = next((p[2] for p in find(fp, 'property') if p[1] == 'Value'), '')
        at = first(fp, 'at')
        fx, fy = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 else 0.0
        a = math.radians(-rot)

        def tf(px, py):
            return fx + px * math.cos(a) - py * math.sin(a), fy + px * math.sin(a) + py * math.cos(a)

        crt = []
        for kind in ('fp_line', 'fp_rect', 'fp_poly', 'fp_circle', 'fp_arc'):
            for g in find(fp, kind):
                lay = first(g, 'layer')
                if lay and lay[1].endswith('CrtYd'):
                    for k in ('start', 'end', 'mid', 'center'):
                        n = first(g, k)
                        if n:
                            crt.append(tf(float(n[1]), float(n[2])))
                    pp = first(g, 'pts')
                    if pp:
                        crt += [tf(float(q[1]), float(q[2])) for q in find(pp, 'xy')]
        pads = []
        for p in find(fp, 'pad'):
            pa, size, drill = first(p, 'at'), first(p, 'size'), first(p, 'drill')
            dd = [v for v in (drill[1:] if drill else []) if not isinstance(v, list)]
            oval = bool(dd) and dd[0] == 'oval'
            dims = [float(v) for v in (dd[1:] if oval else dd) if re.match(r'^[\d.]+$', str(v))]
            prot = rot + (float(pa[3]) if len(pa) > 3 else 0.0)
            pads.append({'num': p[1], 'kind': p[2], 'at': to_board(*tf(float(pa[1]), float(pa[2]))),
                         'size': (float(size[1]), float(size[2])), 'drill': dims, 'oval': oval, 'rot': prot})
        box = None
        if crt:
            bx = [to_board(*q) for q in crt]
            box = (min(q[0] for q in bx), min(q[1] for q in bx), max(q[0] for q in bx), max(q[1] for q in bx))
        parts[ref] = {'ref': ref, 'value': val, 'lib': fp[1], 'side': 'top' if first(fp, 'layer')[1].startswith('F') else 'bottom',
                      'at': to_board(fx, fy), 'rot': rot, 'box': box, 'pads': pads}
    return {'w': xmax - xmin, 'h': ymax - ymin, 't': thickness, 'r': radius, 'parts': parts,
            'origin_kicad': (xmin, ymax)}


# --------------------------------------------------------------------------
# SVG helpers (plain attributes only, so GitHub renders them)

INK, THIN, MUTED, FILL, ACCENT, ACCENT_FILL = '#111111', '#444444', '#777777', '#e6e6e6', '#1c5cab', '#cde2fb'
FONT = "font-family='Helvetica, Arial, sans-serif'"


class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.items = w, h, []

    def add(self, s):
        self.items.append(s)

    def text(self, x, y, s, size=11, anchor='start', color=INK, weight='normal', rotate=None):
        tr = f" transform='rotate({rotate} {x:.1f} {y:.1f})'" if rotate is not None else ''
        s = s.replace('&', '&amp;').replace('<', '&lt;')
        self.add(f"<text x='{x:.1f}' y='{y:.1f}' font-size='{size}' text-anchor='{anchor}' fill='{color}' font-weight='{weight}' {FONT}{tr}>{s}</text>")

    def line(self, x1, y1, x2, y2, color=THIN, width=1, dash=None):
        d = f" stroke-dasharray='{dash}'" if dash else ''
        self.add(f"<line x1='{x1:.1f}' y1='{y1:.1f}' x2='{x2:.1f}' y2='{y2:.1f}' stroke='{color}' stroke-width='{width}'{d}/>")

    def rect(self, x, y, w, h, stroke=INK, fill='none', width=1, dash=None, rx=0):
        d = f" stroke-dasharray='{dash}'" if dash else ''
        self.add(f"<rect x='{x:.1f}' y='{y:.1f}' width='{w:.1f}' height='{h:.1f}' rx='{rx:.1f}' stroke='{stroke}' fill='{fill}' stroke-width='{width}'{d}/>")

    def circle(self, cx, cy, r, stroke=INK, fill='none', width=1, dash=None):
        d = f" stroke-dasharray='{dash}'" if dash else ''
        self.add(f"<circle cx='{cx:.1f}' cy='{cy:.1f}' r='{r:.1f}' stroke='{stroke}' fill='{fill}' stroke-width='{width}'{d}/>")

    def arrow(self, x1, y1, x2, y2, color=THIN, width=1):
        self.line(x1, y1, x2, y2, color, width)
        a = math.atan2(y2 - y1, x2 - x1)
        for s in (+1, -1):
            self.line(x2, y2, x2 - 7 * math.cos(a + s * 0.4), y2 - 7 * math.sin(a + s * 0.4), color, width)

    def dim_h(self, x1, x2, y, label, ext_from=None):
        """Horizontal dimension at drawing y with extension lines from ext_from y."""
        if ext_from is not None:
            for x in (x1, x2):
                self.line(x, ext_from, x, y + (4 if y > ext_from else -4), MUTED, 0.6)
        self.line(x1, y, x2, y, THIN, 0.8)
        for x, s in ((x1, 1), (x2, -1)):
            self.line(x, y, x + s * 6, y - 3, THIN, 0.8)
            self.line(x, y, x + s * 6, y + 3, THIN, 0.8)
        self.text((x1 + x2) / 2, y - 4, label, 10.5, 'middle')

    def dim_v(self, x, y1, y2, label, ext_from=None):
        if ext_from is not None:
            for y in (y1, y2):
                self.line(ext_from, y, x + (4 if x > ext_from else -4), y, MUTED, 0.6)
        self.line(x, y1, x, y2, THIN, 0.8)
        for y, s in ((y1, 1), (y2, -1)):
            self.line(x, y, x - 3, y + s * 6, THIN, 0.8)
            self.line(x, y, x + 3, y + s * 6, THIN, 0.8)
        self.text(x - 5, (y1 + y2) / 2, label, 10.5, 'middle', rotate=-90)

    def save(self, path, title, desc):
        body = '\n'.join(self.items)
        path.write_text(
            f"<svg xmlns='http://www.w3.org/2000/svg' width='{self.w}' height='{self.h}' viewBox='0 0 {self.w} {self.h}'>\n"
            f"<title>{title}</title><desc>{desc}</desc>\n"
            f"<rect x='0' y='0' width='{self.w}' height='{self.h}' fill='#ffffff'/>\n{body}\n</svg>\n")


def title_block(svg, title, scale_note):
    x, y, w = svg.w - 300, svg.h - 52, 290
    svg.rect(x, y, w, 44, INK, '#ffffff', 1)
    svg.line(x, y + 22, x + w, y + 22, MUTED, 0.6)
    svg.text(x + 8, y + 16, f'uCap v1 — {title}', 12, weight='bold')
    svg.text(x + 8, y + 38, f'mm · {scale_note} · from ucap/ucap.kicad_pcb', 10, color=THIN)


# --------------------------------------------------------------------------
# Drawings

S = 16  # px per mm


def plan_view(b, side):
    """Top or bottom view. Bottom view is mirrored (as seen from below)."""
    W, H = b['w'], b['h']
    ml, mt = 110, (230 if side == 'top' else 80)
    svg = Svg(int(ml + W * S + 330), int(mt + H * S + 150))
    mirror = side == 'bottom'

    def X(x):
        return ml + ((W - x) if mirror else x) * S

    def Y(y):
        return mt + (H - y) * S

    # Board outline
    svg.rect(X(W) if mirror else X(0), Y(H), W * S, H * S, INK, '#fbfbfb', 2, rx=b['r'] * S)
    # Origin marker (lower-left in top view; lower-right when mirrored)
    ox, oy = X(0), Y(0)
    svg.line(ox, oy, ox + (-26 if mirror else 26), oy, ACCENT, 1.2)
    svg.line(ox, oy, ox, oy - 26, ACCENT, 1.2)
    svg.circle(ox, oy, 3, ACCENT, ACCENT)
    svg.text(ox + (-30 if mirror else 30), oy + 4, '+X', 10, 'end' if mirror else 'start', ACCENT)
    svg.text(ox, oy - 30, '+Y', 10, 'middle', ACCENT)
    svg.text(ox, oy + 16, '(0, 0)', 10, 'middle', ACCENT)

    parts = b['parts']
    # Components on this side: courtyard boxes
    for ref, p in sorted(parts.items()):
        if p['side'] != side or not p['box'] or ref.startswith(('H', 'TP')):
            continue
        x0, y0, x1, y1 = p['box']
        key = ref in LABELS
        fill = ACCENT_FILL if ref.startswith('J') else (FILL if key else '#f1f1f1')
        svg.rect(min(X(x0), X(x1)), Y(y1), abs(X(x1) - X(x0)), (y1 - y0) * S,
                 INK if key else MUTED, fill, 1 if key else 0.6)
        if key:
            cx, cy = (X(x0) + X(x1)) / 2, Y((y0 + y1) / 2)
            if (x1 - x0) < 3.0:   # too small to hold a label: put it above
                svg.text(cx, Y(y1) - 6, LABELS[ref], 9.5, 'middle', INK, 'bold')
            else:
                svg.text(cx, cy - 2, ref, 11, 'middle', weight='bold')
                svg.text(cx, cy + 11, LABELS[ref], 9, 'middle', THIN)
    # Connector cues
    for ref in ('J1', 'J2', 'J3', 'J4', 'J5', 'J6'):
        p = parts[ref]
        if p['side'] != side:
            continue
        if ref == 'J1':
            # USB-C opens toward +Y; plug overmold envelope beyond the edge
            cx = X(p['at'][0])
            ow, ot = USBC_OVERMOLD
            svg.rect(cx - ow / 2 * S, Y(H) - 9.0 * S, ow * S, 9.0 * S - 3, ACCENT, 'none', 1, '5 4')
            svg.text(cx, Y(H) - 9.0 * S - 6, f'USB-C plug overmold zone {ow} mm wide (keep clear)', 10, 'middle', ACCENT)
            svg.arrow(cx, Y(H) - 3.5 * S, cx, Y(p['box'][3]) + 4, ACCENT, 1.4)
            svg.text(cx + 8, Y(H) - 2.2 * S, 'plug enters from edge', 9.5, 'start', ACCENT)
        else:
            # Vertical JST SH: plug enters perpendicular to the board (toward viewer)
            pin1 = next(q for q in p['pads'] if q['num'] == '1')
            svg.circle(X(pin1['at'][0]), Y(pin1['at'][1]), 3.2, INK, INK)
            x0, y0, x1, y1 = p['box']
            mx = min(X(x0), X(x1)) + 9
            my = Y(y1) + 10
            svg.circle(mx, my, 6, ACCENT, '#ffffff', 1.2)
            svg.circle(mx, my, 1.8, ACCENT, ACCENT)
    # Mounting holes
    for ref in ('H1', 'H2'):
        p = parts[ref]
        pad = p['pads'][0]
        cx, cy = X(pad['at'][0]), Y(pad['at'][1])
        svg.circle(cx, cy, pad['size'][0] / 2 * S, INK, '#ffffff', 1)
        svg.circle(cx, cy, pad['drill'][0] / 2 * S, INK, '#d0d0d0', 1.4)
        svg.line(cx - 22, cy, cx + 22, cy, MUTED, 0.6, '6 2 1 2')
        svg.line(cx, cy - 22, cx, cy + 22, MUTED, 0.6, '6 2 1 2')
        lab = 'H1 · sense' if ref == 'H1' else 'H2 · GND'
        svg.text(cx, cy - pad['size'][0] / 2 * S - 8, lab, 10, 'middle', ACCENT if ref == 'H1' else INK, 'bold')
    # USB shell slots (plated through)
    for q in parts['J1']['pads']:
        if q['kind'] == 'thru_hole' and q['oval']:
            w, h = q['drill'][0], q['drill'][1] if len(q['drill']) > 1 else q['drill'][0]
            cx, cy = X(q['at'][0]), Y(q['at'][1])
            svg.rect(cx - w / 2 * S, cy - h / 2 * S, w * S, h * S, INK, '#d0d0d0', 0.8, rx=w / 2 * S)
    # Bottom-only call-outs: test pads and BOOT0 spot
    if side == 'bottom':
        for ref in ('TP3', 'TP4'):
            pad = parts[ref]['pads'][0]
            cx, cy = X(pad['at'][0]), Y(pad['at'][1])
            svg.circle(cx, cy, pad['size'][0] / 2 * S, INK, '#f5d58a', 1)
            svg.text(cx, cy + pad['size'][0] / 2 * S + 12, LABELS[ref], 9, 'middle', THIN)
        p = parts['R10']
        x0, y0, x1, y1 = p['box']
        svg.rect(min(X(x0), X(x1)) - 3, Y(y1) - 3, abs(X(x1) - X(x0)) + 6, (y1 - y0) * S + 6, ACCENT, 'none', 1.2, '4 3')

    # Dimensions
    svg.dim_h(X(0), X(W), Y(0) + 62, f'{W:.2f}', ext_from=Y(0) + 6)
    svg.dim_v(X(W if mirror else 0) - 62, Y(H), Y(0), f'{H:.2f}', ext_from=X(W if mirror else 0) - 6)
    h1, h2 = parts['H1']['pads'][0]['at'], parts['H2']['pads'][0]['at']
    svg.dim_h(X(0), X(h2[0]), Y(0) + 26, f'{h2[0]:.2f}', ext_from=Y(h2[1]))
    svg.dim_h(X(h2[0]), X(h1[0]), Y(0) + 26, f'{h1[0] - h2[0]:.2f}')
    svg.dim_h(X(h1[0]), X(W), Y(0) + 26, f'{W - h1[0]:.2f}')
    svg.dim_v(X(W if mirror else 0) - 30, Y(h1[1]), Y(0), f'{h1[1]:.2f}', ext_from=X(h1[0]))
    if side == 'top':
        ux = parts['J1']['at'][0]
        svg.dim_h(X(0), X(ux), Y(H) - 9.0 * S - 30, f'{ux:.2f} to USB centre', ext_from=Y(H) - 2)
    svg.text(X(W if mirror else 0) - 62, Y(0) + 96, f"Corner radius R{b['r']:.1f} (4×).  Board {b['t']:.1f} mm thick.  Holes Ø{parts['H1']['pads'][0]['drill'][0]:.1f} for M2.", 10.5)

    # Legend
    lx, ly = ml + W * S + 36, mt
    svg.text(lx, ly, 'Top side' if side == 'top' else 'Bottom side (seen from below, mirrored)', 13, weight='bold')
    rows = [
        (lambda x, y: svg.rect(x, y - 9, 18, 12, INK, ACCENT_FILL), 'connector (courtyard)'),
        (lambda x, y: svg.rect(x, y - 9, 18, 12, INK, FILL), 'labelled part (courtyard)'),
        (lambda x, y: (svg.circle(x + 9, y - 3, 6, ACCENT, '#ffffff', 1.2), svg.circle(x + 9, y - 3, 1.8, ACCENT, ACCENT)),
         'plug enters toward the viewer'),
        (lambda x, y: svg.circle(x + 9, y - 3, 3.2, INK, INK), 'pin 1'),
        (lambda x, y: svg.rect(x, y - 9, 18, 12, ACCENT, 'none', 1, '5 4'), 'keep-out / access zone'),
    ]
    for i, (draw, label) in enumerate(rows):
        draw(lx, ly + 26 + i * 22)
        svg.text(lx + 28, ly + 26 + i * 22, label, 10.5)
    notes = ([
        'J3–J6 are VERTICAL JST SH: cables plug in from',
        'above, so the lid needs room for plug + bend.',
        'H1 is the capacitance sense electrode, not GND:',
        'mounting through it changes the reading.',
        'H2 is GND.',
        'D1 (STAT LED) faces up: light-pipe position.',
    ] if side == 'top' else [
        'J2 (SWD) is vertical: plug enters from below.',
        'R10 (dashed box) + TP4 = BOOT0 jumper spot,',
        'needed only for a first flash of a blank board.',
        'L1 is the tallest bottom part after J2 (2.0 mm).',
        'Standoffs: bottom parts reach 4.32 mm (J2),',
        'or 2.0 mm without J2 populated/used.',
    ])
    for i, s in enumerate(notes):
        svg.text(lx, ly + 150 + i * 16, s, 10.5, color=THIN)
    title_block(svg, 'top view' if side == 'top' else 'bottom view', f'1 mm = {S} px')
    return svg


def side_view(b):
    """Elevation looking at the board from the -Y edge (USB edge is the far side)."""
    W, T = b['w'], b['t']
    parts = b['parts']
    top_max = max(HEIGHTS[r] for r in HEIGHTS if parts[r]['side'] == 'top')
    bot_max = max(HEIGHTS[r] for r in HEIGHTS if parts[r]['side'] == 'bottom')
    ml, mt = 130, 70
    zone = JST_CABLE_ZONE
    svg = Svg(int(ml + W * S + 400), int(mt + (zone + top_max + T + bot_max + zone * 0.6) * S + 120))

    def X(x):
        return ml + x * S

    z0 = mt + (zone + top_max) * S   # drawing y of board top surface

    def Z(z):                        # z: + up from board top surface
        return z0 - z * S

    # Board
    svg.rect(X(0), Z(0), W * S, T * S, INK, '#d9d9d9', 1.6)
    # Parts by side, using courtyard X extents
    def part(ref, h, dash=None, fill=FILL):
        p = parts[ref]
        x0, _, x1, _ = p['box']
        if p['side'] == 'top':
            svg.rect(X(x0), Z(h), (x1 - x0) * S, h * S, INK, fill, 1, dash)
        else:
            svg.rect(X(x0), Z(-T), (x1 - x0) * S, h * S, INK, fill, 1, dash)
    for ref in ('U1', 'D1'):
        part(ref, HEIGHTS[ref])
    part('L1', HEIGHTS['L1'])
    part('J1', USB_EST, '4 3', 'none')   # outline only: silhouettes overlap in elevation
    for ref in ('J3', 'J4', 'J5', 'J6', 'J2'):
        part(ref, HEIGHTS[ref], fill=ACCENT_FILL)
    # Cable zones above the vertical JSTs and below J2
    xs = [parts[r]['box'] for r in ('J3', 'J4', 'J5', 'J6')]
    jx0, jx1 = min(q[0] for q in xs), max(q[2] for q in xs)
    svg.rect(X(jx0), Z(top_max + zone), (jx1 - jx0) * S, zone * S, ACCENT, 'none', 1, '5 4')
    svg.text(X((jx0 + jx1) / 2), Z(top_max + zone) - 6, f'~{zone:.0f} mm plug + cable bend (estimate)', 10, 'middle', ACCENT)
    j2 = parts['J2']['box']
    svg.rect(X(j2[0]), Z(-T - bot_max), (j2[2] - j2[0]) * S, zone * 0.6 * S, ACCENT, 'none', 1, '5 4')
    svg.text(X(j2[0]) - 6, Z(-T - bot_max) + zone * 0.3 * S, 'SWD plug', 10, 'end', ACCENT)
    # Labels
    for ref, h in (('J1', USB_EST), ('U1', HEIGHTS['U1']), ('D1', HEIGHTS['D1'])):
        x0, _, x1, _ = parts[ref]['box']
        svg.text(X((x0 + x1) / 2), Z(h) - 4, ref + (' (est.)' if ref == 'J1' else ''), 9.5, 'middle', THIN)
    svg.text(X((jx0 + jx1) / 2), Z(top_max) + 14, 'J3–J6', 10, 'middle', weight='bold')
    svg.text(X((j2[0] + j2[2]) / 2), Z(-T - bot_max / 2) + 4, 'J2', 10, 'middle', weight='bold')
    l1 = parts['L1']['box']
    svg.text(X((l1[0] + l1[2]) / 2), Z(-T - HEIGHTS['L1'] / 2) + 4, 'L1', 10, 'middle', weight='bold')
    # Dimensions on the right
    rx = X(W) + 40
    svg.dim_v(rx, Z(top_max), Z(0), f'{top_max:.2f}', ext_from=X(jx1))
    svg.dim_v(rx, Z(0), Z(-T), f'{T:.1f}', ext_from=X(W))
    svg.dim_v(rx, Z(-T), Z(-T - bot_max), f'{bot_max:.2f}', ext_from=X(j2[2]))
    svg.dim_v(rx + 40, Z(top_max), Z(-T - bot_max), f'{top_max + T + bot_max:.2f} parts envelope', ext_from=rx + 6)
    svg.dim_h(X(0), X(W), Z(-T - bot_max) + 70 + zone * 0.6 * S - 50, f'{W:.2f}', ext_from=Z(-T) + 4)
    # Notes
    lx, ly = X(W) + 110, mt + 10
    svg.text(lx, ly, 'Side elevation', 13, weight='bold')
    notes = [
        'Viewed from the edge opposite USB (−Y).',
        'Heights from KiCad 3D models, mm above',
        'the surface each part sits on:',
        f'  JST SH vertical (J2–J6)  {HEIGHTS["J3"]:.2f}',
        f'  L1 (bottom)              {HEIGHTS["L1"]:.2f}',
        f'  D1 LED                   {HEIGHTS["D1"]:.2f}',
        f'  U1 QFN-48                {HEIGHTS["U1"]:.2f}',
        f'  other top parts      ≤ {TOP_OTHER_MAX:.2f}',
        f'  other bottom parts   ≤ {BOTTOM_OTHER_MAX:.2f}',
        f'J1 USB-C: no 3D model in KiCad; ~{USB_EST:.1f}',
        'shown dashed. Check the Molex',
        '105450-0101 drawing before relying on it.',
        'Cable zones are estimates: measure with',
        'the actual Qwiic / SWD cables.',
    ]
    for i, s in enumerate(notes):
        svg.text(lx, ly + 24 + i * 16, s, 10.5, color=THIN)
    title_block(svg, 'side elevation', f'1 mm = {S} px')
    return svg


def dimensions_md(b):
    parts = b['parts']
    ok = b['origin_kicad']
    lines = [
        '# Dimensions (generated)',
        '',
        '<!-- Generated by docs/mechanical/tools/make_drawings.py from ucap/ucap.kicad_pcb. Do not edit by hand. -->',
        '',
        f"Origin (0, 0) is the lower-left corner of the board's bounding box in the top view "
        f"(KiCad ({ok[0]:.3f}, {ok[1]:.3f})). +X right, +Y toward the USB edge. Millimetres.",
        '',
        f"- Board: **{b['w']:.2f} × {b['h']:.2f} mm**, {b['t']:.1f} mm thick, corner radius {b['r']:.1f} mm.",
        '',
        '## Holes',
        '',
        '| Feature | X | Y | Drill | Pad | Net / use |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    for ref, use in (('H1', 'capacitance sense electrode (not GND)'), ('H2', 'GND')):
        pad = parts[ref]['pads'][0]
        lines.append(f"| {ref} | {pad['at'][0]:.2f} | {pad['at'][1]:.2f} | Ø{pad['drill'][0]:.2f} | Ø{pad['size'][0]:.2f} | {use} |")
    for q in parts['J1']['pads']:
        if q['kind'] == 'thru_hole' and q['oval']:
            lines.append(f"| J1 shell slot | {q['at'][0]:.2f} | {q['at'][1]:.2f} | {q['drill'][0]:.2f} × {q['drill'][1]:.2f} slot | {q['size'][0]:.2f} × {q['size'][1]:.2f} | USB-C shell (GND) |")
    lines += ['', '## Connectors and key parts', '',
              '| Ref | Use | Side | Centre X | Centre Y | Courtyard X | Courtyard Y | Height | Mating |',
              '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for ref in ('J1', 'J2', 'J3', 'J4', 'J5', 'J6', 'D1', 'U1', 'L1', 'U3', 'R10', 'TP3', 'TP4'):
        p = parts[ref]
        bx = p['box']
        # Courtyard box for real outlines; test pads have only a circle, so
        # use the pad centre and its size instead.
        full = bx and bx[0] != bx[2] and bx[1] != bx[3]
        if full:
            cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
            crx, cry = f"{bx[0]:.2f} – {bx[2]:.2f}", f"{bx[1]:.2f} – {bx[3]:.2f}"
        else:
            pad = p['pads'][0]
            cx, cy = pad['at']
            crx = cry = f"Ø{pad['size'][0]:.2f} pad"
        h = HEIGHTS.get(ref)
        other = TOP_OTHER_MAX if p['side'] == 'top' else BOTTOM_OTHER_MAX
        hs = f'{h:.2f}' if h else (f'~{USB_EST:.1f} (verify)' if ref == 'J1' else f'≤ {other:.2f}')
        mating = {'J1': 'from +Y edge', 'J2': 'from below'}.get(ref, 'from above' if ref.startswith('J') else '')
        lines.append(f"| {ref} | {LABELS.get(ref, p['value'])} | {p['side']} | {cx:.2f} | {cy:.2f} | {crx} | {cry} | {hs} | {mating} |")
    lines += ['', '## Pin 1 of each JST SH socket', '', '| Ref | Pin 1 X | Pin 1 Y |', '| --- | --- | --- |']
    for ref in ('J2', 'J3', 'J4', 'J5', 'J6'):
        q = next(q for q in parts[ref]['pads'] if q['num'] == '1')
        lines.append(f"| {ref} | {q['at'][0]:.2f} | {q['at'][1]:.2f} |")
    over = parts['J1']['box'][3] - b['h']
    lines += ['', f"J1's courtyard reaches {over:.2f} mm past the +Y board edge (receptacle lip).", '']
    return '\n'.join(lines)


def main():
    b = load()
    (OUT / 'img').mkdir(parents=True, exist_ok=True)
    plan_view(b, 'top').save(OUT / 'img' / 'top.svg', 'uCap v1 top view',
                             'Dimensioned top view: outline, mounting holes, connectors and keep-outs.')
    plan_view(b, 'bottom').save(OUT / 'img' / 'bottom.svg', 'uCap v1 bottom view',
                                'Bottom view seen from below: SWD socket, BOOT0 spot, test pads.')
    side_view(b).save(OUT / 'img' / 'side.svg', 'uCap v1 side elevation',
                      'Board thickness, part heights and cable clearance zones.')
    (OUT / 'dimensions.md').write_text(dimensions_md(b))
    print(f"board {b['w']:.2f} x {b['h']:.2f} x {b['t']:.1f} mm; wrote img/top.svg, img/bottom.svg, img/side.svg, dimensions.md")


if __name__ == '__main__':
    main()
