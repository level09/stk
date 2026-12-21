# stkit

Write stkit in lowercase. Preserve `stk` in commands, imports and existing technical identifiers.

## Use

Use [the green lockup](logo/stkit-green.svg) on ink and [the ink lockup](logo/stkit-ink.svg) on light backgrounds. Use the hound alone in square spaces. Each SVG has a transparent PNG equivalent in logo/. The green hound and bone lettering have contrast ratios of 11.67 and 16.32 against the site's ink background.

The site's standing greyhound inspired this new profile. The ear folds back into the curve of the neck.

Keep at least one eye width (4 grid units) clear on each side of the artwork. Use the lockup at 82 CSS pixels wide or larger. Below that, use the hound alone at 32 pixels or larger. Use the dedicated favicon for browser tabs. Keep the proportions and direction. Do not retype the wordmark, add effects or animate the logo itself.

Use ink `#0a0b0d` and bone `#e8eaec` for surfaces and text. Reserve green `#58e08a` for the hound, actions and passed checks on ink. Use ink text on green. Set interface copy in a sans serif and commands in monospace.

Keep this guide, the SVGs, icons and source together in version control. Copy only the required exports into a website. They work without the generator or an installed font.

## Construction

| Feature | Grid units |
| --- | --- |
| Tile | 32 x 32 |
| Silhouette width | 30 |
| Brow to jaw | 7 |
| Eye opening | 4 x 1.5 |
| Nose to lettering | 5 |
| Inter Bold cap height | 16 |

[Construction](construction/grid.svg) shows the dimensions. The profile is asymmetric by design. Its ink area is 258.17 square units and its centroid is (15.48, 14.46). The nape curves share a tangent at (15, 13). The lettering uses Inter Bold at -0.04 em tracking, with a 3.38 unit capital stem. The font metadata specifies SIL Open Font License 1.1. The lettering is outlined.

[Size tests](construction/sizes.png) show the original above the favicon cut at 16, 32, 64 and 128 px. At 16 px the standard eye cleared 63.5% of pixel (9, 4). Doubling the opening height to 3 units cleared 99.2%. The deeper cut makes the eye too prominent at large sizes, so only the browser icons use it.

Use favicon/favicon.svg and favicon/favicon.ico for browsers, icon-180.png for Apple touch and 192 and 512 for the manifest.

## Rebuild

From the project root, set PYTHONPATH to the precision-logo skill's scripts directory for logokit and outline_text. Install rsvg-convert and supply Inter Bold locally.

```sh
uv run --no-project --with numpy,pillow,fonttools,uharfbuzz brand/source/build.py /path/to/Inter-Bold.ttf
uv run --no-project --with numpy,pillow,fonttools brand/source/verify.py
```
