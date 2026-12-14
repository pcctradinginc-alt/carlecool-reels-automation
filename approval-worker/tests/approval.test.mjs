import test from "node:test";
import assert from "node:assert/strict";
import { createHmac, webcrypto } from "node:crypto";
import worker from "../src/index.js";

globalThis.crypto ||= webcrypto;
const key = "a-dedicated-very-long-private-secret-for-unit-tests";
const sha = "a".repeat(64);
const base = "https://carlecool-test.example.workers.dev";
function link(choice) {
  const path = "review/15/990/" + sha + "/" + choice + "/" + (Math.floor(Date.now()/1000) + 3600);
  const mac = createHmac("sha256", key).update(path).digest("hex");
  return base + "/" + path + "/" + mac;
}
function harness({deleted=false,sources=undefined,commentFails=null,commentList=[]}={}) {
  let used = null, posted = [];
  const env = {
    APPROVAL_LINK_SECRET: key,
    GITHUB_REPOSITORY: "pcctradinginc-alt/carlecool-reels-automation",
    GITHUB_APPROVAL_TOKEN: "test-private-owner-pat",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            return {
              async first() { return used; },
              async run() {
                if (sql.startsWith("DELETE")) { const had = used; used = null; return { meta: { changes: had ? 1 : 0 } }; }
                if (used) return { meta: { changes: 0 } };
                used = { issue: args[0], action: args[3] };
                return { meta: { changes: 1 } };
              },
            };
          },
        };
      },
    },
  };
  const initialFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("/issues/15")) {
      if (deleted) return {ok:false,status:410};
      return { ok: true, json: async () => ({
        state: "open", labels: [{name:"carlecool-review"}],
        body: "<!-- CARLECOOL_APPROVAL_JSON\n" +
          JSON.stringify({run_id:990,sha256:sha,...(sources?{footage_sources:sources}:{})}) +
          "\nEND_CARLECOOL_APPROVAL_JSON -->",
      }) };
    }
    if (url.includes("/issues/15/comments?")) {
      if (commentList === "down") throw Error("offline");
      return { ok: true, json: async () => commentList };
    }
    if (url.endsWith("/issues/15/comments")) {
      if (commentFails) return { ok: false, status: commentFails };
      posted.push(JSON.parse(options.body).body);
      return { ok: true, json: async () => ({ id: 123 }) };
    }
    throw Error("Unexpected URL");
  };
  return {env, posted, used: () => used, restore(){globalThis.fetch = initialFetch;}};
}
function post(url,origin=base,{confirmation=true,fetchSite}={}){
  const parsed=new URL(url);
  const payload=parsed.pathname.slice(1).split("/").slice(0,-1).join("/");
  const mac=createHmac("sha256",key).update("form-confirm/v1/"+payload).digest("hex");
  const headers={"Content-Type":"application/x-www-form-urlencoded"};
  if(origin!==null)headers.Origin=origin;
  if(fetchSite)headers["Sec-Fetch-Site"]=fetchSite;
  return new Request(url,{method:"POST",headers,
    body:"consent=yes"+(confirmation?"&confirmation="+mac:"")});
}
test("GET scans never post or reserve approval",async()=>{
  const h=harness();
  try{
    const response=await worker.fetch(new Request(link("tiktok")),h.env);
    assert.equal(response.status,200);
    const html=await response.text();
    assert.match(html,/Jetzt Veröffentlichung freigeben/);
    assert.match(html,/checkbox/);
    assert.deepEqual(h.posted,[]);
    const other=await worker.fetch(new Request(link("instagram")),h.env);
    assert.equal(other.status,200);
  }finally{h.restore();}
});
test("a confirmed POST chooses one platform; competing link is blocked",async()=>{
  const h=harness();
  try{
    const first=await worker.fetch(post(link("tiktok")),h.env);
    assert.equal(first.status,200);
    assert.deepEqual(h.posted,["/publish tiktok"]);
    const second=await worker.fetch(post(link("both")),h.env);
    assert.equal(second.status,409);
    assert.deepEqual(h.posted,["/publish tiktok"]);
  }finally{h.restore();}
});
test("discard emits only /reject; missing form signature and tampered URL cannot act",async()=>{
  const h=harness();
  try{
    const invalid=await worker.fetch(post(link("discard"),"https://attacker.invalid",{confirmation:false}),h.env);
    assert.equal(invalid.status,403);
    const url=link("both").replace("/both/","/tiktok/");
    const tampered=await worker.fetch(new Request(url),h.env);
    assert.equal(tampered.status,403);
    assert.deepEqual(h.posted,[]);
    // owner, 14 Dec: a rejection always names a reason
    const noReason=await worker.fetch(post(link("discard")),h.env);
    assert.equal(noReason.status,400);
    assert.deepEqual(h.posted,[]);
    const req=post(link("discard"));
    const discarded=await worker.fetch(new Request(link("discard"),{method:"POST",headers:req.headers,body:await req.text()+"&reason=other"}),h.env);
    assert.equal(discarded.status,200);
    assert.deepEqual(h.posted,["/reject other"]);
  }finally{h.restore();}
});

test("one-click reason link opens the form with that reason ticked; unknown reasons are refused",async()=>{
  const h=harness();
  try{
    const html=await (await worker.fetch(new Request(link("discard-theme")),h.env)).text();
    assert.match(html,/Ablehnen: Bilder passen nicht zum Thema/);
    assert.match(html,/value='theme' checked/);
    assert.deepEqual(h.posted,[]);
    assert.equal((await worker.fetch(new Request(link("discard-constructor")),h.env)).status,404);
    assert.equal((await worker.fetch(new Request(link("discard-nonsense")),h.env)).status,404);
    const url=link("discard-theme");
    const req=post(url);
    const ok=await worker.fetch(new Request(url,{method:"POST",headers:req.headers,body:await req.text()+"&reason=theme"}),h.env);
    assert.equal(ok.status,200);
    assert.deepEqual(h.posted,["/reject theme"]);
  }finally{h.restore();}
});

test("deleted GitHub review (410) shows final state, never posts or reserves",async()=>{
  const h=harness({deleted:true});
  try {
    const response=await worker.fetch(new Request(link("tiktok")),h.env);
    assert.equal(response.status,410);
    assert.match(await response.text(),/Entwurf gelöscht/);
    assert.deepEqual(h.posted,[]);
    const postResponse=await worker.fetch(post(link("tiktok")),h.env);
    assert.equal(postResponse.status,410);
    assert.deepEqual(h.posted,[]);
  } finally {h.restore();}
});

test("privacy-mode browser omitting Origin can confirm only a signed GET-form token",async()=>{
  const h=harness();
  try{
    const url=link("tiktok");
    const get=await worker.fetch(new Request(url),h.env);
    assert.equal(get.status,200);
    const html=await get.text();
    const match=html.match(/name='confirmation' value='([0-9a-f]{64})'/);
    assert.ok(match,"GET form includes independently signed confirmation token");
    const noToken=await worker.fetch(post(url,null,{confirmation:false}),h.env);
    assert.equal(noToken.status,403);
    assert.deepEqual(h.posted,[]);
    const crossSite=await worker.fetch(post(url,null,{confirmation:false,fetchSite:"cross-site"}),h.env);
    assert.equal(crossSite.status,403);
    assert.deepEqual(h.posted,[]);
    // Some in-app browsers send Origin: null or Sec-Fetch-Site: cross-site.
    // A valid secret-derived form HMAC + consent must still succeed.
    const valid=await worker.fetch(post(url,"null",{fetchSite:"cross-site"}),h.env);
    assert.equal(valid.status,200);
    assert.deepEqual(h.posted,["/publish tiktok"]);
  }finally{h.restore();}
});

test("request without token cannot confirm even with a valid signed review URL",async()=>{
  const h=harness();
  try{
    const url=link("instagram");
    const req=post(url,base,{confirmation:false});
    assert.equal((await worker.fetch(req,h.env)).status,403);
    assert.deepEqual(h.posted,[]);
  }finally{h.restore();}
});
test("tokenized cross-origin form succeeds only because of explicit signed confirmation",async()=>{
  const h=harness();
  try{
    const url=link("tiktok");
    // Headers are only hints, not credentials. Cross-site with no form MAC fails.
    assert.equal((await worker.fetch(post(url,"https://attacker.invalid",{confirmation:false}),h.env)).status,403);
    assert.deepEqual(h.posted,[]);
    // A legitimately generated form can be submitted from an in-app browser
    // whose visible origin differs from the Worker URL.
    assert.equal((await worker.fetch(post(url,"https://privacy-browser.invalid",{confirmation:true}),h.env)).status,200);
    assert.deepEqual(h.posted,["/publish tiktok"]);
  }finally{h.restore();}
});

const clips=[{id:"a",title:"Pool at dusk",provider:"coverr",used:true},{id:"b",title:"Unused",provider:"pexels",used:false},
  {id:"c",title:"Convertible",provider:"nara",used:true},{id:"d",title:"Neon diner",provider:"pixabay",used:true}];
function postClips(url,values,consent=true){
  const parsed=new URL(url);
  const payload=parsed.pathname.slice(1).split("/").slice(0,-1).join("/");
  const mac=createHmac("sha256",key).update("form-confirm/v1/"+payload).digest("hex");
  const body=values.map(v=>"clip="+v).concat(consent?["consent=yes"]:[],["confirmation="+mac]).join("&");
  return new Request(url,{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded",Origin:base},body});
}
test("replace link: GET lists the used clips with the clicked one ticked, posts nothing",async()=>{
  const h=harness({sources:clips});
  try{
    const r=await worker.fetch(new Request(link("replace-2")),h.env);
    assert.equal(r.status,200);
    const html=await r.text();
    assert.match(html,/value='2' checked/);
    assert.match(html,/Neon diner/);
    assert.doesNotMatch(html,/Unused/);
    assert.deepEqual(h.posted,[]);
  }finally{h.restore();}
});
test("replace POST posts /revise replace with the ticked clips once",async()=>{
  const h=harness({sources:clips});
  try{
    const r=await worker.fetch(postClips(link("replace-2"),["3","2"]),h.env);
    assert.equal(r.status,200);
    assert.deepEqual(h.posted,["/revise replace 2,3"]);
    const again=await worker.fetch(postClips(link("replace-0"),["0"]),h.env);
    assert.equal(again.status,409);
    assert.deepEqual(h.posted,["/revise replace 2,3"]);
  }finally{h.restore();}
});
test("replace POST rejects unused, foreign, all or no clips and missing consent",async()=>{
  const h=harness({sources:clips});
  try{
    for(const values of [[],["1"],["7"],["0","2","3"],["2;x"]])
      assert.equal((await worker.fetch(postClips(link("replace-2"),values),h.env)).status,400);
    assert.equal((await worker.fetch(postClips(link("replace-2"),["2"],false),h.env)).status,400);
    assert.equal((await worker.fetch(new Request(link("replace-1")),h.env)).status,409);
    assert.equal((await worker.fetch(new Request(link("replace-99")),h.env)).status,404);
    assert.deepEqual(h.posted,[]);
  }finally{h.restore();}
});

test("signed rejection accepts several reasons once, and never accepts arbitrary commands",async()=>{
  const h=harness();
  try{
    const url=link("discard");
    const html=await (await worker.fetch(new Request(url),h.env)).text();
    assert.match(html,/Mehrfachauswahl/);
    const send=async params=>{
      const req=post(url);
      return worker.fetch(new Request(url,{method:"POST",headers:req.headers,body:await req.text()+params}),h.env);
    };
    for(const bad of ["&reason=%2Fpublish","&reason=fast&reason=slow","&reason=constructor"])
      assert.equal((await send(bad)).status,400);
    assert.deepEqual(h.posted,[]);
    assert.equal((await send("&reason=sync&reason=coherence&reason=theme&reason=sync")).status,200);
    assert.equal((await send("&reason=sync")).status,409);
    assert.deepEqual(h.posted,["/reject sync coherence theme"]);
  }finally{h.restore();}
});

// Audit, 13 Dec: optional scene marks on the rejection form.
test("rejection form lists the used scenes and posts only valid scene marks",async()=>{
  const h=harness({sources:clips});
  try{
    const url=link("discard");
    const html=await (await worker.fetch(new Request(url),h.env)).text();
    assert.match(html,/Welche Szenen/);
    assert.match(html,/name='scene' value='2'/);
    assert.doesNotMatch(html,/Unused/);
    assert.match(html,/Songstelle passt nicht/);
    const send=async params=>{
      const req=post(url);
      return worker.fetch(new Request(url,{method:"POST",headers:req.headers,body:await req.text()+params}),h.env);
    };
    for(const bad of ["&scene=1","&scene=9","&scene=x","&reason=sync&scene=2%3Brm"])
      assert.equal((await send(bad)).status,400);
    assert.deepEqual(h.posted,[]);
    assert.equal((await send("&reason=sync&reason=theme&scene=3&scene=2&scene=3")).status,200);
    assert.deepEqual(h.posted,["/reject sync theme scenes=2,3"]);
  }finally{h.restore();}
});

// Audit, 13 Dec: counted song links.
function clickDb({tableExists=true,broken=false}={}){
  const calls=[];
  let table=tableExists;
  const exec=(sql,args)=>{
    calls.push({sql,args});
    if(broken)throw Error("D1_ERROR: internal");
    if(/^CREATE TABLE IF NOT EXISTS song_clicks/.test(sql)){table=true;return {meta:{changes:0}};}
    if(!table)throw Error("D1_ERROR: no such table: song_clicks");
    return null;
  };
  const statement=(sql,args=[])=>({
    bind(...a){return statement(sql,a);},
    async run(){return exec(sql,args)||{meta:{changes:1}};},
    async all(){return exec(sql,args)||{results:[{day:"2026-12-13",platform:"tt",track:"",clicks:4}]};},
  });
  return {calls,writes:()=>calls.filter(c=>/^INSERT/.test(c.sql)),DB:{prepare(sql){return statement(sql);}}};
}
test("song link redirects to the configured song page and counts without personal data",async()=>{
  const db=clickDb();
  const env={APPROVAL_LINK_SECRET:key,DB:db.DB,SONG_LINK_URL:"https://open.spotify.com/artist/x"};
  const r=await worker.fetch(new Request(base+"/go/tt/123",{headers:{"User-Agent":"Mozilla/5.0 (iPhone)"}}),env);
  assert.equal(r.status,302);
  assert.equal(r.headers.get("Location"),"https://open.spotify.com/artist/x");
  assert.equal(db.writes().length,1);
  assert.deepEqual(db.writes()[0].args.slice(1),["tt","123"]);
  assert.doesNotMatch(JSON.stringify(db.calls),/iPhone/);
  await worker.fetch(new Request(base+"/go/ig",{headers:{"User-Agent":"facebookexternalhit/1.1"}}),env);
  assert.equal(db.writes().length,1);
  const evil=await worker.fetch(new Request(base+"/go/tt"),{...env,SONG_LINK_URL:"https://attacker.invalid/x"});
  assert.match(evil.headers.get("Location"),/^https:\/\/open\.spotify\.com\//);
  assert.equal((await worker.fetch(new Request(base+"/go/xx"),env)).status,404);
});
test("click stats need a fresh signature",async()=>{
  const db=clickDb();
  const env={APPROVAL_LINK_SECRET:key,DB:db.DB};
  const exp=String(Math.floor(Date.now()/1000)+600);
  const mac=createHmac("sha256",key).update("go-stats/"+exp).digest("hex");
  const ok=await worker.fetch(new Request(base+"/go-stats/"+exp+"/"+mac),env);
  assert.equal(ok.status,200);
  assert.equal((await ok.json()).rows[0].clicks,4);
  assert.equal((await worker.fetch(new Request(base+"/go-stats/"+exp+"/"+"0".repeat(64)),env)).status,403);
});
test("click stats create a missing song_clicks table instead of failing with HTTP 500",async()=>{
  const exp=String(Math.floor(Date.now()/1000)+600);
  const mac=createHmac("sha256",key).update("go-stats/"+exp).digest("hex");
  const fresh=clickDb({tableExists:false});
  const ok=await worker.fetch(new Request(base+"/go-stats/"+exp+"/"+mac),{APPROVAL_LINK_SECRET:key,DB:fresh.DB});
  assert.equal(ok.status,200);
  assert.match(fresh.calls[0].sql,/^CREATE TABLE IF NOT EXISTS song_clicks/);
  const counted=clickDb({tableExists:false});
  const r=await worker.fetch(new Request(base+"/go/bio",{headers:{"User-Agent":"Mozilla/5.0"}}),{APPROVAL_LINK_SECRET:key,DB:counted.DB});
  assert.equal(r.status,302);
  assert.equal(counted.writes().length,1);
  const broken=clickDb({broken:true});
  const bad=await worker.fetch(new Request(base+"/go-stats/"+exp+"/"+mac),{APPROVAL_LINK_SECRET:key,DB:broken.DB});
  assert.equal(bad.status,503);
  assert.deepEqual(await bad.json(),{error:"database"});
});

test("a failed GitHub comment releases the reservation so the link works again",async()=>{
  const h=harness({commentFails:502});
  try{
    const response=await worker.fetch(post(link("tiktok")),h.env);
    assert.equal(response.status,503);
    assert.match(await response.text(),/Link ist wieder frei/);
    assert.equal(h.used(),null);
  }finally{h.restore();}
});
test("a comment that GitHub created despite an error counts as delivered",async()=>{
  const h=harness({commentFails:502,commentList:[{body:"/publish tiktok"}]});
  try{
    const response=await worker.fetch(post(link("tiktok")),h.env);
    assert.equal(response.status,200);
    assert.notEqual(h.used(),null);
  }finally{h.restore();}
});
test("GitHub unreachable after a failed comment keeps the reservation (no blind retry)",async()=>{
  const h=harness({commentFails:502,commentList:"down"});
  try{
    const response=await worker.fetch(post(link("tiktok")),h.env);
    assert.equal(response.status,502);
    assert.notEqual(h.used(),null);
  }finally{h.restore();}
});

test("the cron trigger dispatches exactly one regular slot run", async () => {
  const { dispatchSlotRun } = await import("../src/index.js");
  const calls = [];
  const saved = globalThis.fetch;
  globalThis.fetch = async (url, init) => { calls.push({ url, init }); return new Response(null, { status: 204 }); };
  try {
    await dispatchSlotRun({ GITHUB_REPOSITORY: "pcctradinginc-alt/carlecool-reels-automation", GITHUB_APPROVAL_TOKEN: "t" });
  } finally { globalThis.fetch = saved; }
  assert.equal(calls.length, 1);
  assert.match(calls[0].url, /actions\/workflows\/daily-reel\.yml\/dispatches$/);
  assert.deepEqual(JSON.parse(calls[0].init.body), { ref: "main", inputs: { slot_run: true } });
});

test("the cron trigger reports a refused dispatch", async () => {
  const { dispatchSlotRun } = await import("../src/index.js");
  const saved = globalThis.fetch;
  globalThis.fetch = async () => new Response("{}", { status: 403 });
  try {
    await assert.rejects(dispatchSlotRun({ GITHUB_REPOSITORY: "a/b", GITHUB_APPROVAL_TOKEN: "t" }), /github-http-403/);
  } finally { globalThis.fetch = saved; }
});
