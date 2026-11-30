# Link preview image

`map/og.png` (1200×630) is the picture X and other sites show for a Player Pool link.
`og.html` draws it from `map/data.json`. To redraw it after a big data change:

1. Copy `map/data.json` next to `og.html`, and the Archivo 500, 600 and 800 woff2 files
   (`npm install @fontsource/archivo`, then `node_modules/@fontsource/archivo/files`) into `fonts/`.
2. Serve the folder (`python3 -m http.server`), open `og.html` in Chrome at 1200×630 and
   screenshot the canvas to `map/og.png`.

X caches preview images for days; to force a new one, change the image URL (e.g. `og.png?v=2`) in the meta tags.
