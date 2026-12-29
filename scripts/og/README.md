# Link preview image

`map/og.jpg` (1200×630) is the picture X, Discord and other places show for a Playerpool link.
`og.js` draws it in the site's own page: the front page's logo, headline and colours, and the players as on
the phone's front page. To redraw it when the front page changes or after a big data change:

1. In an empty folder: `npm install d3@7.9.0 @fontsource-variable/archivo`. Playwright has to be installed globally.
2. `node scripts/og/og.js <that folder> new.png [player]`. Without a player (their key, the Liquipedia page) it takes the one
   on a top 20 team whose old teammates are spread over the most countries.
3. Save it as a JPEG in `map/og.jpg`, quality 90, under 300 KB (WhatsApp skips larger ones):
   `python -c "from PIL import Image; Image.open('new.png').convert('RGB').save('map/og.jpg', quality=90, optimize=True, progressive=True, subsampling=0)"`
4. Apps keep old pictures for days, so raise the number in `og.jpg?v=2` in `index.html` and the small pages in `map/`.

Keep the bottom left corner empty: X puts the link's title there. The headline and the line under it are written in
`og.js`, and the link's title and description in the `og:` tags in `index.html`. Change them together with the front page.
