// Playerpool's MCP server: who's asking, and the plain HTTP around it. What it answers is in data.ts.
import {answer, load} from "./data.ts";

const BASE = "https://izgxecebxoflmlitnmgh.supabase.co", SELF = BASE + "/functions/v1/mcp";
// the project's public key, which Supabase gives every function
const env = k => typeof Deno === "undefined" ? "" : Deno.env.get(k) || "";
const KEY = (() => { try { const k = JSON.parse(env("SUPABASE_PUBLISHABLE_KEYS")); return k.default || Object.values(k)[0]; } catch (e) { return env("SUPABASE_ANON_KEY"); } })();

// ---- who's asking
const rest = (f, args, token) => fetch(BASE + "/rest/v1/rpc/" + f, {method: "POST", headers: {apikey: KEY, Authorization: "Bearer " + token, "Content-Type": "application/json"}, body: JSON.stringify(args)});
// Until sign-in for apps is switched on in Supabase (Authentication > OAuth Server) nobody could sign in, so what's
// public stays open. Only Supabase's own "it's switched off" counts: no answer, or any other, means sign in.
let needs = false, askedAt = 0;
async function signInNeeded() {
  if (needs || Date.now() - askedAt < 6e4) return needs;
  try { const r = await fetch(BASE + "/.well-known/oauth-authorization-server/auth/v1"), j = await r.json().catch(() => ({})); needs = !(r.status === 404 && j.error_code === "feature_disabled"); } catch (e) { return true; }
  askedAt = Date.now(); return needs;
}
const known = new Map();   // token -> [on, when], for half a minute, so turning it off works almost at once
async function gate(req) {
  if (!await signInNeeded()) return {me: null};
  const token = (/^Bearer\s+(\S+)$/i.exec(req.headers.get("authorization") || "") || [])[1]; if (!token) return {no: 401};
  let k = known.get(token);
  if (!k || Date.now() - k[1] > 3e4) {
    let r; try { r = await rest("ai_on", {}, token); } catch (e) { return {no: 503}; }
    if (r.status === 401 && /api key/i.test(await r.clone().text())) return {no: 503};   // ours, not theirs: signing in again wouldn't help
    if (r.status === 401 || r.status === 403) { known.delete(token); return {no: 401}; } if (!r.ok) return {no: 503};   // the database checks the token
    if (known.size > 500) known.clear(); known.set(token, k = [await r.json() === true, Date.now()]);
  }
  return {me: {on: k[0], ask: async (f, a) => { const r = await rest(f, a, token); if (!r.ok) throw new Error(f + " " + r.status); return r.json(); }}};
}
// tells an assistant where to sign in (RFC 9728)
const META = {resource: SELF, resource_name: "Playerpool", authorization_servers: [BASE + "/auth/v1"], bearer_methods_supported: ["header"], scopes_supported: ["profile"]};

const CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type, accept, authorization, mcp-protocol-version, mcp-session-id", "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Access-Control-Expose-Headers": "WWW-Authenticate"};
const send = (b, status = 200, more = {}) => new Response(b === null ? null : JSON.stringify(b), {status, headers: {...CORS, ...(b === null ? {} : {"Content-Type": "application/json"}), ...more}});
export async function handle(req) {
  if (req.method === "OPTIONS") return send(null, 204);
  if (req.method === "GET" && /\/(\.well-known\/)?oauth-protected-resource\/?$/.test(new URL(req.url).pathname)) return send(META);
  if (req.method === "GET" && /\/health\/?$/.test(new URL(req.url).pathname)) {   // can it ask the database, and is sign-in on
    const r = await fetch(BASE + "/rest/v1/rpc/leetify_on", {method: "POST", headers: {apikey: KEY, "Content-Type": "application/json"}, body: "{}"}).catch(() => null); return send({database: !!r && r.ok, sign_in: await signInNeeded()}, r && r.ok ? 200 : 503); }
  if (req.method !== "POST") return new Response("Playerpool's MCP server. Add this address as a custom connector in an AI assistant.", {status: 405, headers: {...CORS, Allow: "POST, OPTIONS"}});
  const {me, no} = await gate(req);
  if (no === 401) return send({jsonrpc: "2.0", id: null, error: {code: -32001, message: "Sign in to Playerpool"}}, 401, {"WWW-Authenticate": `Bearer resource_metadata="${SELF}/oauth-protected-resource"`});
  if (no) return send({jsonrpc: "2.0", id: null, error: {code: -32603, message: "Playerpool can't check who you are right now. Try again in a minute."}}, 503);
  const text = await req.text(); if (text.length > 20000) return send({jsonrpc: "2.0", id: null, error: {code: -32600, message: "Too large"}}, 413);
  let q; try { q = JSON.parse(text); } catch (e) { return send({jsonrpc: "2.0", id: null, error: {code: -32700, message: "Not JSON"}}, 400); }
  if (Array.isArray(q)) { const r = (await Promise.all(q.slice(0, 10).map(x => answer(x, load, me)))).filter(Boolean); return r.length ? send(r) : send(null, 202); }
  const r = await answer(q, load, me); return r ? send(r) : send(null, 202);
}
if (typeof Deno !== "undefined") Deno.serve(handle);
