// Places countries and players for Playerpool's map.
// Input: data/build/graph.json from build_map.py. Output: map/data.json.
//
// Each country is a circle of its players, packed so current teammates sit together
// and bigger dots (higher-ranked teams) come first. Countries keep the positions they
// had on the earlier map; a country that is new gets a spot from its rough place on a
// world map, and a short simulation pushes overlapping circles apart.
import { readFileSync, writeFileSync } from "node:fs";
import { packSiblings, packEnclose } from "d3-hierarchy";
import { forceSimulation, forceX, forceY, forceCollide } from "d3-force";

const [, , inPath, outPath] = process.argv;
const g = JSON.parse(readFileSync(inPath, "utf8"));

// Rough centres (latitude, longitude) used only for countries the earlier map didn't have.
const LATLON = {
  ad:[42.5,1.5], ae:[24,54], af:[33,65], al:[41,20], am:[40,45], ar:[-34,-64], at:[47.5,14.5], au:[-25,134],
  az:[40.5,47.5], ba:[44,18], bd:[24,90], be:[50.8,4.5], bg:[42.7,25.5], bh:[26,50.5], bn:[4.5,114.7], bo:[-17,-65],
  br:[-10,-52], by:[53.7,28], ca:[56,-100], ch:[46.8,8.2], cl:[-33,-71], cn:[35,103], co:[4,-73], cr:[10,-84],
  cy:[35,33], cz:[49.8,15.5], de:[51,10], dk:[56,10], do:[19,-70.5], dz:[28,3], ec:[-1.5,-78], ee:[58.7,25.5],
  eg:[26.5,30], es:[40,-4], fi:[64,26], fr:[46.5,2.5], gb:[54,-2], ge:[42,43.5], gr:[39,22], gt:[15.5,-90.3],
  hk:[22.3,114.2], hn:[15,-86.5], hr:[45.2,15.5], hu:[47,19.5], id:[-2,118], ie:[53.2,-8], il:[31.5,34.8], in:[22,79],
  iq:[33,44], ir:[32,53], is:[65,-18], it:[42.8,12.5], jo:[31,36], jp:[36,138], kg:[41.5,75], kh:[12.5,105],
  kr:[36.5,127.8], kw:[29.3,47.7], kz:[48,67], lb:[33.9,35.8], lt:[55.2,24], lu:[49.8,6.1], lv:[56.9,24.6], ma:[32,-6],
  md:[47,28.5], me:[42.7,19.3], mk:[41.6,21.7], mn:[46.8,103], mo:[22.2,113.5], mt:[35.9,14.4], mx:[23.5,-102], my:[3.5,102],
  ng:[9,8], nl:[52.2,5.5], no:[62,10], np:[28.3,84], nz:[-41.5,173], om:[21,57], pa:[8.5,-80], pe:[-9.5,-75],
  ph:[12.5,122], pk:[30,70], pl:[52,19.5], ps:[31.9,35.2], pt:[39.6,-8], py:[-23.4,-58.4], qa:[25.3,51.2], ro:[45.9,25],
  rs:[44,21], ru:[56,38], sa:[24,45], se:[62,15], sg:[1.35,103.8], si:[46.1,14.8], sk:[48.7,19.7], sv:[13.8,-88.9],
  sy:[35,38], th:[15,101], tj:[38.8,71], tm:[39,59.5], tn:[34,9.5], tr:[39,35], tw:[23.7,121], ua:[49,31.5],
  us:[39.5,-98], uy:[-32.8,-56], uz:[41.5,64], ve:[7,-66], vn:[16,107], xk:[42.6,20.9], za:[-29,24],
};

// ---- pack each country's players
const byCc = new Map();
g.nodes.forEach((n, i) => { if (!byCc.has(n.cc)) byCc.set(n.cc, []); byCc.get(n.cc).push(i); });
const PAD = 1.2;
const local = new Map();   // cc -> {R, pos: [[i, dx, dy]]}
for (const [cc, idx] of byCc) {
  // group current teammates, biggest groups and biggest dots first
  const groups = new Map();
  for (const i of idx) { const k = g.nodes[i].team_key || `_${i}`; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(i); }
  const order = [...groups.values()]
    .map(gr => gr.sort((a, b) => g.nodes[b].r - g.nodes[a].r))
    .sort((a, b) => (g.nodes[b[0]].r - g.nodes[a[0]].r) || (b.length - a.length))
    .flat();
  const circles = order.map(i => ({ i, r: g.nodes[i].r + PAD }));
  packSiblings(circles);
  const enc = packEnclose(circles);
  local.set(cc, { R: enc.r + 8, pos: circles.map(c => [c.i, c.x - enc.x, c.y - enc.y]) });
}

// ---- place countries: old positions where known, a world-map fit for new ones
const old = g.old_clusters || {};
const fitPts = Object.values(old).filter(c => LATLON[c.cc]);
function fit(get) {   // least squares v = a*u + b
  const n = fitPts.length; let su = 0, sv = 0, suu = 0, suv = 0;
  for (const c of fitPts) { const [u, v] = get(c); su += u; sv += v; suu += u * u; suv += u * v; }
  const a = (n * suv - su * sv) / (n * suu - su * su || 1); return [a, (sv - a * su) / n];
}
const [ax, bx] = fit(c => [LATLON[c.cc][1], c.x]);
const [ay, by] = fit(c => [LATLON[c.cc][0], c.y]);
const meanX = fitPts.reduce((s, c) => s + c.x, 0) / (fitPts.length || 1);
const meanY = fitPts.reduce((s, c) => s + c.y, 0) / (fitPts.length || 1);

const cl = [...local.entries()].map(([cc, l]) => {
  let x, y, anchored = true;
  if (old[cc]) ({ x, y } = old[cc]);
  else if (LATLON[cc]) { x = ax * LATLON[cc][1] + bx; y = ay * LATLON[cc][0] + by; }
  else { x = meanX; y = meanY; anchored = false; }
  return { cc, x, y, ax: x, ay: y, R: l.R, n: byCc.get(cc).length, anchored };
});
forceSimulation(cl)
  .force("x", forceX(d => d.ax).strength(d => d.anchored ? 0.25 : 0.02))
  .force("y", forceY(d => d.ay).strength(d => d.anchored ? 0.25 : 0.02))
  .force("collide", forceCollide(d => d.R + 10).strength(1).iterations(4))
  .stop().tick(400);

// ---- write the map data in the page's compact format
const pos = new Map();
for (const c of cl) for (const [i, dx, dy] of local.get(c.cc).pos) pos.set(i, [c.x + dx, c.y + dy]);
const r1 = v => Math.round(v * 10) / 10;
const out = {
  updated: g.updated,
  updated_at: g.updated_at,
  lastdata: g.lastdata,
  countries: g.countries,
  clusters: cl.map(c => ({ cc: c.cc, x: r1(c.x), y: r1(c.y), R: r1(c.R), n: c.n })),
  // 0 nick, 1 cc, 2 est, 3 tier, 4 best, 5 bteam, 6 bdate, 7 status, 8 now, 9 last, 10 m,
  // 11 x, 12 y, 13 r, 14 Liquipedia page, 15 name, 16 birth date, 17 roles,
  // 18 nationality source, 19 other nationalities, 20 earnings (USD),
  // 21 contract [since, kind, 25/50/75% months, loan from, loan to, benched since, source,
  //    % leaving within 6 months, within 12, warning signs, reported end, its source],
  // 22 FACEIT [id, nickname, Elo, level, how linked] or [],
  // 23 team results with the player in the lineup (Valve ranked matches) or []:
  //    [matches, wins, vs top 30, wins vs top 30, same four for the last 12 months,
  //     spells [[team, first match, last match, matches, wins, vs top 30, wins vs top 30,
  //              team rank before (-1 = before Valve's first snapshot), after (or now), best while on the ranked roster
  //              (0 = unranked), still there 1/0]]]
  // 24 only for an unclear status: the day of the last FACEIT match, when it's recent enough for the Players list
  nodes: g.nodes.map((n, i) => { const [x, y] = pos.get(i); return [
    n.nick, n.cc, n.est, n.tier, n.best, n.bteam, n.bdate, n.status, n.now, n.last, n.m,
    r1(x), r1(y), n.r, n.page, n.name, n.birth, n.roles, n.natsrc, n.cc2, n.earn,
    n.contract || [], n.faceit || [], n.res || [], ...(n.faceit_last ? [n.faceit_last] : [])]; }),
  edges: g.edges,
  // team builder: [nick, cc, Liquipedia page, name, team now, last team, [[player index, months coached]]]
  coaches: g.coaches || [],
  regions: g.regions || {},
  // Valve match data behind the team results: {from, to, snapshot, matches, players, ...}
  valve: g.valve || null,
  stats: g.stats,
};
writeFileSync(outPath, JSON.stringify(out));
console.log(`Map data: ${out.nodes.length} players in ${out.clusters.length} countries, ${out.edges.length} links -> ${outPath}`);
