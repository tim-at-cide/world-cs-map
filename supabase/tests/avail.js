// does private.take_data agree with avail() on the page?
// Needs a local Postgres on /tmp/pg:5544.
const fs=require("fs"),{spawnSync}=require("child_process"),R=require("path").join(__dirname,"../../"),J=f=>JSON.parse(fs.readFileSync(R+"map/"+f));const src=fs.readFileSync(R+"map/index.html","utf8");
const psql=(q,d="avx")=>{const r=spawnSync("psql",[`host=/tmp/pg port=5544 user=postgres dbname=${d}`,"-XqAt","-v","ON_ERROR_STOP=1"],{input:q,encoding:"utf8",maxBuffer:1e8});if(r.status)throw Error(r.stderr);return r.stdout.trim()};
psql("drop database if exists avx with (force)","postgres");psql("create database avx","postgres");psql(fs.readFileSync(R+"supabase/tests/stub.sql","utf8"));for(const f of fs.readdirSync(R+"supabase/migrations").sort())psql(fs.readFileSync(R+(f.includes("jobs")?"supabase/tests/stub_jobs.sql":"supabase/migrations/"+f),"utf8"));
const d=J("data.json"),x=J("extra.json");psql(`select private.take_data($j$${JSON.stringify(d)}$j$,$j$${JSON.stringify(x)}$j$,'{}')`);
const got=JSON.parse(psql("select json_object_agg(key,json_build_array(avail,lo,rank,region,rep)) from private.player_state"));
const cut=(a,b)=>src.slice(src.indexOf(a),src.indexOf(b,src.indexOf(a)));
const av=new Function("D","R","mon","pctTxt",cut("const in6 =","\n")+"\n"+cut("const thisMonth =","\n")+"\n"+cut("const repLow =","\n")+"\n"+cut("const dayN =","// Who could be had")+"\n"+cut("const LIKELY =","\n")+"\n"+cut("function avail(n)","\nconst AVK")+"\nreturn avail;")(d,null,s=>s,s=>s);
let bad=0,n=0,c={};for(const a of d.nodes){const key=a[14]||a[0]+"|"+a[1],e=x.p[key]||[],ct=a[21]||[],fr=ct.length>9;let p6=(fr?ct[9]:e[2])??null;const nw=x.nw[key];if(nw&&p6!=null)p6=nw[0];const rep=(e.length>8?e[5]:fr?ct[12]:e[5])||"";const r=av({status:a[7],ct,last:a[9],rep,repQ:"",p6,fc:a[22]||[]});const g=got[key];n++;c[g[0]]=(c[g[0]]||0)+1;const v=x.val[key],lo=a[7]==="free"||v==="free"?0:v?v[0]:null,rg=x.vrs[a[1]];if((r?r.k:null)!==g[0]||lo!==g[1]||(e[0]??null)!==g[2]||(rg==null||rg<0?null:rg)!==g[3]||rep!==g[4]){if(bad++<8)console.log(key,r&&r.k,lo,e[0],rg,rep,g)}}
console.log(n,"players,",bad,"differ",c);psql("drop database avx with (force)","postgres");
process.exit(bad?1:0);
