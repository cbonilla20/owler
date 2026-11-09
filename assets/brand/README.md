# Owler brand assets

| File | Use |
|---|---|
| `owler-logo.svg` | Logo on its own dark rounded square. Vector. Use this one first |
| `owler-mark.svg` | The same owl without the background, for placing on your own surface |
| `owler-logo-1024.png`, `owler-icon-256.png`, `favicon-32.png` | Raster exports of the logo |
| `social-preview.png` (1280x640) | Upload under GitHub: Settings > General > Social preview (GitHub offers no CLI or API for this) |
| `make_logo.py`, `social-preview.html` | Sources. Re-run `python3 assets/brand/make_logo.py` after changes |

Concept: an owl head built from interconnected knowledge-graph nodes and thin edges (the ontology), with two concentric amber
eyes (precision). Palette from the Zarb kit: slate `#0F172A`, cyan `#06B6D4`, amber `#F59E0B`. No text, no gradients, symmetric.

**How it was made:** drawn in code (`make_logo.py`) from your prompt's concept. It was **not** made by Qwen-Image: oMLX lists
that model but has no image endpoint, and the pack needs the separate mlx-serve runtime, which is not installed. If you install
it later, a generated version can sit beside this one.

PNG export: `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --window-size=1024,1024 --screenshot=out.png file://$PWD/owler-logo.svg`
