from pathlib import Path
from xml.etree import ElementTree as ET

import logokit as kit
from fontTools.pens.momentsPen import MomentsPen
from fontTools.svgLib.path import parse_path
from hound import TILE, Hound
from PIL import Image

root = Path(__file__).resolve().parents[1]
checks = kit.Checks()
for svg in root.rglob("*.svg"):
    tree = ET.parse(svg)
    if svg.parent.name == "construction":
        continue
    icon = svg.stem == "favicon"
    d = tree.find("{*}path").attrib["d"]
    assert d == Hound(6 if icon else 3).path
    if svg.stem.startswith("stkit"):
        assert tree.findall("{*}path")[1].attrib["fill-rule"] == "nonzero"
    if svg.stem not in ("hound-ink", "favicon"):
        continue
    # Integrate the outer contour and subtract the opening irrespective of winding.
    moments = []
    for part in d.split("M")[1:]:
        pen = MomentsPen(None)
        parse_path("M" + part, pen)
        moments.append((abs(pen.area), pen.momentX / pen.area, pen.momentY / pen.area))
    a, x, y = moments[0]
    b, u, v = moments[1]
    stats = kit.ink_stats(kit.ink(d, TILE, TILE, 3200, "evenodd"), TILE)
    checks.add("area", stats["area"], a - b, 0.04)
    checks.add("cx", stats["cx"], (a * x - b * u) / (a - b), 0.005)
    checks.add("cy", stats["cy"], (a * y - b * v) / (a - b), 0.005)
    checks.add("width", stats["x1"] - stats["x0"], 30, 0.04)
    opening = 1 - kit.ink(d, TILE, TILE, 16, "evenodd")[4, 9]
    print(svg.stem, "eye clearance", opening)
    if icon:
        assert opening > 0.8

assert Image.open(root / "favicon/favicon.ico").ico.sizes() == {
    (16, 16),
    (32, 32),
    (48, 48),
}
for color in ("#58e08a", "#e8eaec"):
    print("contrast", kit.contrast(color, "#0a0b0d"))
kit.ratio_audit({"tile": 32, "width": 30, "cap": 16, "gap": 5})
assert checks.ok
