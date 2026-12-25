"""A new app's own mark, drawn from its name until someone designs a logo.

The same name always gives the same mark. An app with its own templates/_brand.html
uses none of this, nor the ink frame that goes with it.
"""

import hashlib
from functools import lru_cache
from pathlib import Path

from markupsafe import Markup

# One tile of the mark, 16 units square, drawn from its top left corner.
TILES = (
    "M0 0H16A16 16 0 0 1 0 16Z",
    "M16 0V16A16 16 0 0 1 0 0Z",
    "M16 16H0A16 16 0 0 1 16 0Z",
    "M0 16V0A16 16 0 0 1 16 16Z",
    "M8 0A8 8 0 0 1 8 16A8 8 0 0 1 8 0Z",
    "M0 0H16V16H0Z",
)


@lru_cache
def mark(name):
    """Four different tiles as an SVG: three in the text colour, one green."""
    seed = hashlib.sha256(name.strip().lower().encode()).digest()
    left, tiles = list(TILES), []
    for byte in seed[:4]:
        tiles.append(left.pop(byte % len(left)))
    green = seed[4] % 4
    paths = "".join(
        f'<path fill="{"#58e08a" if i == green else "currentColor"}" '
        f'transform="translate({i % 2 * 16} {i // 2 * 16})" d="{tile}"/>'
        for i, tile in enumerate(tiles)
    )
    # The grey shows where no CSS sets a colour: as an icon on a light or a dark tab.
    return Markup(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" '
        f'color="#7d858c" aria-hidden="true">{paths}</svg>'
    )


def register_mark(app):
    """Give templates ``app_mark()``: None once the app has a logo of its own."""

    def app_mark():
        brand = app.jinja_env.get_template("_brand.html").filename
        if Path(brand).is_relative_to(Path(__file__).parent):
            return mark(app.config.get("APP_NAME", ""))

    app.jinja_env.globals["app_mark"] = app_mark
