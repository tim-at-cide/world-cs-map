// Draws the link preview, map/og.jpg, in the site's own page, so its players, colours and font are the ones people see after the click. See README.md.
// node scripts/og/og.js <folder with node_modules/d3 and node_modules/@fontsource-variable/archivo> <picture.png> [player key]
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../.."), [, , MODS, OUT, WHO] = process.argv;
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml"};
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")); if (!f.startsWith(ROOT) || !fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "text/plain"}); const b = fs.readFileSync(f); r.end(f === path.join(ROOT, "index.html") ? String(b).replace(/\}\s*<\/script>\s*(<\/body>|$)/, m => "window.OG = s => eval(s);\n" + m) : b); });   // the page's own names (N, col, …) are inside a block
const FONT = fs.readFileSync(path.join(MODS, "node_modules/@fontsource-variable/archivo/files/archivo-latin-standard-normal.woff2")).toString("base64");
const CSS = `@font-face{font-family:Archivo;font-weight:100 900;font-stretch:62% 125%;src:url(data:font/woff2;base64,${FONT})}`;

(async () => {
  await new Promise(go => srv.listen(0, go));
  const br = await chromium.launch({args: ["--no-sandbox"]}), c = await br.newContext({viewport: {width: 1200, height: 630}, colorScheme: "light"});
  await c.route(u => !u.href.startsWith("http://localhost"), r => { const u = r.request().url(); return u.includes("/d3/") ? r.fulfill({path: path.join(MODS, "node_modules/d3/dist/d3.min.js"), contentType: "text/javascript"}) : u.includes("family=Archivo") ? r.fulfill({contentType: "text/css", body: CSS}) : r.abort(); });
  const p = await c.newPage(); await p.goto(`http://localhost:${srv.address().port}/`); await p.waitForFunction(() => document.querySelector("#hstats dd"), null, {timeout: 20000});
  const paint = async who => {
    await Promise.all(["expanded 800 60px Archivo", "expanded 700 24px Archivo", "500 20px Archivo"].map(f => document.fonts.load(f)));
    const W = 1200, H = 630, L = 64, cv = document.createElement("canvas"), x = cv.getContext("2d"); cv.width = W; cv.height = H; cv.id = "ogc";
    const ink = (c, a = 1) => { x.globalAlpha = a; return c; }, dot = (a, b, r, c, al) => { x.beginPath(); x.arc(a, b, r, 0, 7); x.fillStyle = ink(c, al); x.fill(); };
    x.fillStyle = col.bg; x.fillRect(0, 0, W, H);
    // the players as on the phone's front page (drawCalm() in index.html), on the right and off the edges
    const x0 = d3.min(N, n => n.x), x1 = d3.max(N, n => n.x), y0 = d3.min(N, n => n.y), y1 = d3.max(N, n => n.y), k = 700 / (y1 - y0);
    const X = n => 520 + k * (n.x - x0), Y = n => H / 2 + k * (n.y - (y0 + y1) / 2), inside = n => X(n) > 600 && X(n) < W - 40 && Y(n) > 40 && Y(n) < H - 70;
    const mates = n => adj[n.i].map(e => [e.a === n ? e.b : e.a, e]), far = n => { const m = mates(n).filter(o => inside(o[0])); return new Set(m.map(o => o[0].cc)).size * 3 + Math.min(20, m.length); };
    const one = who ? N.find(n => pKey(n) === who) : N.filter(n => n.status === "signed" && n.rank && n.rank <= 20 && X(n) > 720 && X(n) < 1000 && Y(n) > 180 && Y(n) < 430).sort((a, b) => far(b) - far(a))[0], lit = new Map(mates(one));
    for (const n of N) if (n !== one && !lit.has(n)) dot(X(n), Y(n), Math.max(1, n.r * k * 0.68), n.status === "free" ? col.okf : col.ink, n.status === "free" ? 0.7 : HOLLOW.has(n.status) ? 0.16 : 0.42);
    // the text's side is clear
    const g = x.createLinearGradient(615, 0, 760, 0); g.addColorStop(0, col.bg); g.addColorStop(1, col.bg.replace("rgb", "rgba").replace(")", ",0)")); x.globalAlpha = 1; x.fillStyle = g; x.fillRect(0, 0, 760, H);
    const cx = X(one), cy = Y(one); x.lineCap = "round";
    for (const [o, e] of lit) if (X(o) > 640) {
      const a = X(o), b = Y(o); x.beginPath(); x.moveTo(cx, cy); x.quadraticCurveTo((cx + a) / 2 + (cy - b) * 0.16, (cy + b) / 2 + (a - cx) * 0.16, a, b);
      x.strokeStyle = ink(col.acc, 0.45 + e.score / 200); x.lineWidth = 1.8 + e.score / 50; x.stroke(); dot(a, b, 4.5, col.ink, 1);
    }
    dot(cx, cy, 12, col.bg, 1); dot(cx, cy, 9, col.acc, 1); x.globalAlpha = 1; x.textBaseline = "middle"; x.font = "expanded 700 24px Archivo"; x.lineJoin = "round"; x.lineWidth = 10; x.strokeStyle = col.bg; x.strokeText(one.nick, cx + 23, cy); x.fillStyle = col.bg; x.fillRect(cx + 12, cy - 11, 14, 22); x.fillStyle = col.ink; x.fillText(one.nick, cx + 23, cy); x.textBaseline = "alphabetic";
    // the logo in the site's top bar, its headline and its first line
    const svg = document.querySelector(".brand svg").cloneNode(true), s0 = document.querySelectorAll(".brand svg, .brand svg *"), s1 = [svg, ...svg.querySelectorAll("*")];
    s0.forEach((e, i) => { const s = getComputedStyle(e); for (const a of ["fill", "stroke", "stroke-width"]) s1[i].style.setProperty(a, s.getPropertyValue(a)); });
    svg.setAttribute("xmlns", "http://www.w3.org/2000/svg"); svg.setAttribute("width", 120); svg.setAttribute("height", 120);
    const im = new Image(); im.src = "data:image/svg+xml," + encodeURIComponent(svg.outerHTML); await im.decode(); x.drawImage(im, L - 5, 52, 46, 46);
    x.letterSpacing = "-0.3px"; x.font = "expanded 800 36px Archivo"; x.fillText("Playerpool", L + 52, 88);
    x.letterSpacing = "-0.9px"; x.font = "expanded 800 62px Archivo"; ["Every pro,", "and everyone", "they've", "played with."].forEach((t, i) => x.fillText(t, L - 3, 206 + i * 65)); x.letterSpacing = "0px";
    x.fillStyle = col.mut; x.font = "500 25px Archivo"; ["Find who's available, who fits your lineup", "and who can vouch for them."].forEach((t, i) => x.fillText(t, L, 458 + i * 34));
    // small, on the right: X puts the link's title over the bottom left corner
    x.font = "500 15px Archivo"; x.textAlign = "right"; const cr = "Player data: Liquipedia, CC BY-SA 3.0"; x.lineWidth = 6; x.strokeStyle = col.bg; x.strokeText(cr, W - 28, H - 22); x.fillText(cr, W - 28, H - 22);
    cv.style.cssText = "position:fixed;left:0;top:0;z-index:9999"; document.body.append(cv);
    return `${one.nick}: ${lit.size} old and current teammates, ${N.length} players`;
  };
  console.log(await p.evaluate(([f, w]) => window.OG("(" + f + ")")(w), [String(paint), WHO]));
  await p.locator("#ogc").screenshot({path: OUT}); await br.close(); srv.close();
})();
