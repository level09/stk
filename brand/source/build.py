import sys
from pathlib import Path

import logokit as kit
from hound import CAP, GAP, NOSE, Hound
from outline_text import Font
from PIL import Image

root = Path(__file__).resolve().parents[1]
ink, bone, green = "#0a0b0d", "#e8eaec", "#58e08a"
mark = Hound()
small = Hound(eye_depth=6)
font = Font(sys.argv[1])
letters, width = font.text("stkit", cap=CAP, x=NOSE + GAP, y=23, track=-0.04)
print("stem", font.stem() * 16, "width", width)


def path(d, color, rule="evenodd"):
    return f'<path fill="{color}" fill-rule="{rule}" d="{d}"/>'


def save(name, w, h, body, size, bg=None):
    file = root / f"{name}.svg"
    kit.write(file, kit.svg(w, h, body, "stkit", bg))
    kit.png(file, file.with_suffix(".png"), size)
    return file


for variant, color, text in [
    ("ink", ink, ink),
    ("bone", bone, bone),
    ("green", green, bone),
]:
    head = path(mark.path, color)
    save("logo/hound-" + variant, 32, 32, head, 1024)
    save("logo/stkit-" + variant, 82, 32, head + path(letters, text, "nonzero"), 1640)

icon = save("favicon/favicon", 32, 32, path(small.path, green), 64, ink)
kit.ico(icon, icon.with_suffix(".ico"))
for size in (180, 192, 512):
    art = f'<g transform="translate(4 4) scale(.75)">{path(mark.path, green)}</g>'

    Image.fromarray(kit.render(kit.svg(32, 32, art, bg=ink), size)).save(
        root / f"favicon/icon-{size}.png"
    )


def group(x, y, k, body):
    return f'<g transform="translate({x} {y}) scale({k})">{body}</g>'


def rect(x, y, w, h, c):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}"/>'


preview = group(195, 80, 10, path(mark.path, green) + path(letters, bone, "nonzero"))
for i, (bg, fg) in enumerate([(bone, ink), (green, ink), (ink, bone)]):
    preview += rect(i * 400, 480, 400, 360, bg) + group(
        i * 400 + 88, 548, 7, path(mark.path, fg)
    )
save("construction/preview", 1200, 840, preview, 1200, ink)

proof = ""
for i, (bg, fg) in enumerate([(ink, green), (bone, ink)]):
    proof += rect(i * 360, 0, 360, 320, bg)
    for j, dog in enumerate([mark, small]):
        for x, s in [(20, 16), (60, 32), (116, 64), (200, 128)]:
            proof += group(
                i * 360 + x, 80 + 160 * j - s / 2, s / 32, path(dog.path, fg)
            )
save("construction/sizes", 720, 320, proof, 720)


def label(x, y, s):
    return f'<text x="{x}" y="{y}" font-family="monospace" font-size="17" fill="{ink}">{s}</text>'


grid = "".join(f"M{i} 0V32 M0 {i}H32 " for i in range(33))
drawing = label(64, 44, "stkit   /   greyhound   /   32 x 32")
drawing += group(
    96,
    120,
    16,
    f'<path d="{grid}" stroke="#b7c0c3" stroke-width=".04"/>' + path(mark.path, ink),
)
drawing += '<path d="M112 119V84 M592 119V84 M112 92H592 M600 248H655 M600 360H655 M644 248V360 M352 528V603 M112 592H352" stroke="#087540" stroke-width="1.5" fill="none"/>'
drawing += (
    label(316, 82, "30 units")
    + label(657, 310, "7")
    + label(218, 617, "15")
    + label(96, 678, "1 square = 1 unit     /     eye opening 4 x 1.5")
)
save("construction/grid", 720, 720, drawing, 1440, bone)
