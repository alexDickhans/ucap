#!/usr/bin/env python3
"""Generate docs/electrical/netlist.md from ucap/ucap.kicad_sch.

Standard library only (no kicad-cli needed). It reads the schematic's
s-expressions, places every symbol pin, joins pins through wires, junction
points on wires, labels with the same name and power symbols, and writes:

  * every net and the pins on it
  * the full U1 (STM32G474CEU6) pin table
  * the unconnected (no-connect) pins

Run from anywhere:  python3 docs/electrical/tools/make_netlist.py
Rerun it after schematic changes; don't edit netlist.md by hand.
"""

import collections
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
SCH = ROOT / "ucap" / "ucap.kicad_sch"
OUT = ROOT / "docs" / "electrical" / "netlist.md"


def parse(text):
    toks = re.findall(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+', text)
    stack = [[]]
    for t in toks:
        if t == "(":
            stack.append([])
        elif t == ")":
            node = stack.pop()
            stack[-1].append(node)
        else:
            stack[-1].append(t[1:-1] if t.startswith('"') else t)
    return stack[0][0]


def kids(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def kid(node, name):
    k = kids(node, name)
    return k[0] if k else None


def key(x, y):
    # Schematic grid is mils-based; 0.01 mm keys are exact enough.
    return (round(x * 100), round(y * 100))


def lib_pins(root):
    libs = {}
    for ls in kid(root, "lib_symbols")[1:]:
        pins = []

        def walk(n, unit):
            for c in n:
                if not (isinstance(c, list) and c):
                    continue
                if c[0] == "symbol":
                    m = re.search(r"_(\d+)_(\d+)$", c[1])
                    walk(c, int(m.group(1)) if m else 0)
                elif c[0] == "pin":
                    at = kid(c, "at")
                    pins.append((unit, kid(c, "number")[1], kid(c, "name")[1],
                                 float(at[1]), float(at[2])))

        walk(ls, 0)
        libs[ls[1]] = pins
    return libs


def build(root):
    libs = lib_pins(root)
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        parent[find(a)] = find(b)

    names = collections.defaultdict(set)
    pins = []
    parts = {}
    for s in kids(root, "symbol"):
        lib = kid(s, "lib_id")[1]
        at = kid(s, "at")
        x, y = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 else 0.0
        mirror = kid(s, "mirror")
        unit = int(kid(s, "unit")[1]) if kid(s, "unit") else 1
        props = {p[1]: p[2] for p in kids(s, "property")}
        ref, val = props.get("Reference", "?"), props.get("Value", "")
        if not ref.startswith("#"):
            parts[ref] = val
        for pu, num, pname, px, py in libs.get(lib, []):
            if pu not in (0, unit):
                continue
            py = -py  # library Y is up, schematic Y is down
            if mirror and mirror[1] == "x":
                py = -py
            if mirror and mirror[1] == "y":
                px = -px
            a = math.radians(-rot)
            c, sn = round(math.cos(a)), round(math.sin(a))
            p = key(x + px * c - py * sn, y + px * sn + py * c)
            find(p)
            if ref.startswith("#PWR"):
                names[p].add(val)
            elif not ref.startswith("#"):
                pins.append((ref, num, pname, p))

    segs = []
    for w in kids(root, "wire"):
        ps = [key(float(q[1]), float(q[2])) for q in kid(w, "pts")[1:]]
        for a, b in zip(ps, ps[1:]):
            union(a, b)
            segs.append((a, b))
    for t in ("label", "global_label", "hierarchical_label"):
        for lab in kids(root, t):
            at = kid(lab, "at")
            p = key(float(at[1]), float(at[2]))
            find(p)
            names[p].add(lab[1])
    points = list(parent)
    for a, b in segs:  # a point lying on a wire joins it (T junctions)
        for p in points:
            if p in (a, b):
                continue
            if a[0] == b[0] == p[0] and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]):
                union(p, a)
            elif a[1] == b[1] == p[1] and min(a[0], b[0]) <= p[0] <= max(a[0], b[0]):
                union(p, a)
    first = {}
    for p, ns in names.items():
        for n in ns:
            if n in first:
                union(p, first[n])
            else:
                first[n] = p
    nc = set()
    for n in kids(root, "no_connect"):
        at = kid(n, "at")
        nc.add(key(float(at[1]), float(at[2])))

    netnames = collections.defaultdict(set)
    for p, ns in names.items():
        netnames[find(p)].update(ns)
    nets = collections.defaultdict(list)
    for ref, num, pname, p in pins:
        nets[find(p)].append((ref, num, pname, p in nc))
    return parts, nets, netnames


def sort_pin(ref, num):
    m = re.match(r"([A-Z]+)(\d+)", ref)
    head = (m.group(1), int(m.group(2))) if m else (ref, 0)
    n = re.match(r"([A-Z]*)(\d+)", num)
    return head, (n.group(1), int(n.group(2))) if n else (num, 0)


def main():
    root = parse(SCH.read_text())
    parts, nets, netnames = build(root)

    named, unnamed, single = [], [], []
    for k, members in nets.items():
        members.sort(key=lambda m: sort_pin(m[0], m[1]))
        nm = "/".join(sorted(netnames.get(k, ())))
        if nm:
            named.append((nm, members))
        elif len(members) == 1:
            single.append(members[0])
        else:
            label = "(" + "–".join(f"{r}.{n}" for r, n, _, _ in members[:2]) + ")"
            unnamed.append((label, members))

    pin_net = {}
    for nm, members in named + unnamed:
        for r, n, pname, _ in members:
            others = [f"{r2}.{n2}" for r2, n2, _, _ in members if r2 != r]
            pin_net[(r, n)] = (pname, nm, others)
    for r, n, pname, isnc in single:
        pin_net[(r, n)] = (pname, "no connect" if isnc else "unconnected", [])

    def fmt(members):
        return ", ".join(f"{r}.{n}" + (f" ({p})" if p and p != n else "")
                         for r, n, p, _ in members)

    out = []
    out.append("# uCap v1 netlist\n")
    out.append("Generated from `ucap/ucap.kicad_sch` by "
               "[`tools/make_netlist.py`](tools/make_netlist.py). "
               "Don't edit by hand; rerun the script after schematic changes.\n")
    out.append("Pins are written `Ref.pin (pin name)`. Unnamed nets are named here "
               "after their first two pins.\n")
    out.append("## Named nets\n")
    out.append("| Net | Pins |\n| --- | --- |")
    power = [x for x in named if x[0].startswith(("+", "GND"))]
    other = [x for x in named if not x[0].startswith(("+", "GND"))]
    for nm, members in power + sorted(other):
        out.append(f"| `{nm}` | {fmt(members)} |")
    out.append("\n## Unnamed nets\n")
    out.append("| Net | Pins |\n| --- | --- |")
    for nm, members in sorted(unnamed):
        out.append(f"| {nm} | {fmt(members)} |")
    out.append("\n## U1 STM32G474CEU6 (QFN-48) pins\n")
    out.append("| Pin | Name | Net | Connects to |\n| --- | --- | --- | --- |")
    u1 = sorted(((n, v) for (r, n), v in pin_net.items() if r == "U1"),
                key=lambda kv: int(kv[0]))
    for n, (pname, nm, others) in u1:
        conn = ", ".join(others)
        if len(others) > 8:
            conn = f"{len(others)} pins (see net above)"
        out.append(f"| {n} | {pname} | {nm} | {conn} |")
    out.append("\n## Parts\n")
    out.append("| Ref | Value |\n| --- | --- |")
    for ref in sorted(parts, key=lambda r: sort_pin(r, "0")):
        out.append(f"| {ref} | {parts[ref]} |")
    OUT.write_text("\n".join(out) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
