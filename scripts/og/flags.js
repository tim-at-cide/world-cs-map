// Draws map/flags.png, the flags in Team Builder's picture: every two-letter flag in flag-icons, 160 × 120 pixels each, 16 to a row, in alphabetical order.
// flag-icons is MIT licensed, © 2013 Panayiotis Lipiridis.
// npm install flag-icons, then: node scripts/og/flags.js <path to node_modules/flag-icons>. Then save it with 256 colours (Pillow's quantize), 230 kB instead of 900. Prints the order, which is FLAGS in index.html.
const fs = require("fs"), path = require("path"), {chromium} = require("playwright");
const dir = path.join(process.argv[2], "flags/4x3"), cc = fs.readdirSync(dir).filter(f => /^[a-z]{2}\.svg$/.test(f) && f !== "xx.svg").map(f => f.slice(0, 2)).sort();
(async () => {
  const b = await chromium.launch(), p = await b.newPage({viewport: {width: 16 * 160, height: Math.ceil(cc.length / 16) * 120}});
  await p.setContent(`<style>body{margin:0;display:grid;grid-template-columns:repeat(16,160px)}img{display:block;width:160px;height:120px}</style>` + cc.map(c => `<img src="data:image/svg+xml;base64,${fs.readFileSync(path.join(dir, c + ".svg")).toString("base64")}">`).join(""));
  await p.waitForFunction(() => [...document.images].every(i => i.complete && i.naturalWidth));
  await p.screenshot({path: path.join(__dirname, "../../map/flags.png")}); await b.close(); console.log(cc.join(""));
})();
