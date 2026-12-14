// CarleCool free Cloudflare Worker: 48-hour signed, single-use review decisions.
// GET: presentation only. POST: owner authorisation via GitHub token, D1 atomic reservation.
const commands = {instagram:"/publish instagram",tiktok:"/publish tiktok",both:"/publish both",discard:"/reject","discard-sync":"/reject sync","discard-footage":"/reject footage"};
const names = {instagram:"Nur Instagram",tiktok:"Nur TikTok",both:"TikTok & Instagram",discard:"Ablehnen – nicht veröffentlichen","discard-sync":"Ablehnen: Bild und Ton passen nicht gut","discard-footage":"Ablehnen: Bildmaterial / Thema der Bilder teilweise nicht gut"};
const reasons = {
  sync: "Musik und Bild sind nicht synchron",
  coherence: "Die Bilder wirken zusammen unstimmig",
  theme: "Bilder passen nicht zum Thema",
  footage: "Bildqualität oder Ausschnitt zu schwach",
  opening: "Der Einstieg fesselt mich nicht",
  emotion: "Emotion oder Höhepunkt fehlt",
  repetition: "Zu viele ähnliche oder bekannte Bilder",
  reference: "Zu weit vom Beispielvideo entfernt",
  fast: "Schnitt zu schnell",
  slow: "Schnitt zu langsam",
  songpart: "Songstelle passt nicht",
  // Creative Director System V2 (13 Dec 2026)
  dsong: "Song passt nicht zum Regisseur",
  dtheme: "Thema passt nicht zum Regisseur",
  lowemotion: "Zu wenig Emotion",
  lowdynamics: "Zu wenig Dynamik",
  artificial: "Wirkt zu künstlich",
  effects: "Zu viele Effekte",
  variety: "Zu wenig Abwechslung",
  nostory: "Keine erkennbare Geschichte",
  imagery: "Falsche Bildwelt",
  colour: "Falsche Farbwelt",
  ending: "Schwaches Ende",
  climax: "Höhepunkt fehlt",
  other: "Anderer Grund"
};
// Owner, 14 Dec: one link per reason in the mail ("discard-<code>"); the page opens with it ticked
function choiceName(choice){
  if(names[choice])return names[choice];
  const code=choice.startsWith("discard-")?choice.slice(8):"";
  return Object.hasOwn(reasons,code)?"Ablehnen: "+reasons[code]:"";
}
function rejectionForm(choice,clips=[]) {
  const rows=Object.entries(reasons).map(([code,label]) =>
    "<label style='display:block;padding:10px 0'><input type='checkbox' name='reason' value='"+code+"'"+
    (choice==="discard-"+code?" checked":"")+"> "+esc(label)+"</label>").join("");
  // Audit, 13 Dec: optional scene marks; "Bilder passen nicht zum Thema" then hits only these scenes.
  const scenes=clips.map((x,i)=>"<label style='display:block;padding:8px 0'><input type='checkbox' name='scene' value='"+x.n+"'> "+
    esc((i+1)+". "+(x.c.title||x.c.motif||x.c.id))+" <small>"+esc(x.c.provider||"")+"</small></label>").join("");
  return "<fieldset style='margin:16px 0;border:1px solid #ccc;border-radius:12px'>"+
    "<legend>Warum ablehnen? Mehrfachauswahl möglich</legend>"+rows+"</fieldset>"+
    (scenes?"<fieldset style='margin:16px 0;border:1px solid #ccc;border-radius:12px'><legend>Welche Szenen? (optional)</legend>"+scenes+"</fieldset>":"");
}
const route = /^\/review\/([1-9]\d*)\/([1-9]\d*)\/([0-9a-f]{64})\/(instagram|tiktok|both|discard|discard-[a-z]{2,12}|replace-(?:[0-9]|[1-3][0-9]))\/(\d{10})\/([0-9a-f]{64})$/;
const headers = {"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store, private","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"};
function esc(s){return String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");}
function page(title,body,status=200){return new Response('<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+esc(title)+' – CarleCool</title><style>body{font:16px system-ui,sans-serif;background:#f6f4f1;color:#202b36;padding:25px}main{max-width:480px;margin:7vh auto;padding:34px;border-radius:16px;background:white}p{line-height:1.5}button{width:100%;background:#202b36;color:white;border:0;border-radius:10px;padding:17px;font-size:16px;margin-top:22px}label{display:flex;gap:12px}input{min-width:20px;min-height:20px;vertical-align:middle}fieldset{min-width:0}@media(max-width:520px){body{padding:4px}main{margin:8px auto;padding:16px}h1{font-size:23px}}</style><main><small>CARLECOOL / STUDIO</small><h1>'+esc(title)+'</h1>'+body+'</main></html>',{status,headers});}
async function verify(env,payload,signature){
  if(!env.APPROVAL_LINK_SECRET || env.APPROVAL_LINK_SECRET.length<32)return false;
  const key=await crypto.subtle.importKey("raw",new TextEncoder().encode(env.APPROVAL_LINK_SECRET),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  const bytes=new Uint8Array(await crypto.subtle.sign("HMAC",key,new TextEncoder().encode(payload)));
  const hex=Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
  if(hex.length!==signature.length)return false;
  let diff=0;for(let i=0;i<hex.length;i++)diff|=hex.charCodeAt(i)^signature.charCodeAt(i);
  return diff===0;
}
// Independent, purpose-bound form token prevents cross-site POSTs when a
// privacy-focused browser omits the Origin header on a normal same-site form.
async function confirmationToken(env, payload) {
  const key=await crypto.subtle.importKey("raw",new TextEncoder().encode(env.APPROVAL_LINK_SECRET),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  const bytes=new Uint8Array(await crypto.subtle.sign("HMAC",key,new TextEncoder().encode("form-confirm/v1/"+payload)));
  return Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
}
async function github(env,path,init={}){
  if(!/^[a-z0-9_.-]+\/[a-z0-9_.-]+$/i.test(env.GITHUB_REPOSITORY||""))throw Error("config-repository");
  if(typeof env.GITHUB_APPROVAL_TOKEN!=="string"||!env.GITHUB_APPROVAL_TOKEN.trim())throw Error("config-token");
  let r;
  try{
    r=await fetch("https://api.github.com/repos/"+env.GITHUB_REPOSITORY+"/"+path,{...init,redirect:"manual",headers:{"Authorization":"Bearer "+env.GITHUB_APPROVAL_TOKEN,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"CarleCool-Review",...(init.headers||{})}});
  }catch(_error){throw Error("github-network")}
  if(!r.ok)throw Error("github-http-"+r.status);
  try{return await r.json()}catch(_error){throw Error("github-response-json")}
}
// Clip replacement (owner, 6 Dec): the mail lists every clip of the Reel; one signed link per
// clip opens this page with all clips as check boxes. After explicit consent the worker posts
// "/revise replace n,m" as the owner; revise.py re-renders the same song without those clips.
// The draft is then finished (D1 action "discard": the old issue is superseded by the new one).
function usedClips(approved){
  return (approved.footage_sources||[]).map((c,n)=>({n,c})).filter(x=>x.c&&x.c.used!==false&&x.c.id).slice(0,40);
}
function replacePage(url,confirmation,clips,clicked){
  const rows=clips.map((x,i)=>"<label style='margin:10px 0'><input type='checkbox' name='clip' value='"+x.n+"'"+(x.n===clicked?" checked":"")+"> <span>"+
    esc((i+1)+". "+(x.c.title||x.c.motif||x.c.id))+"<br><small>"+esc(x.c.provider||"")+"</small></span></label>").join("");
  return page("Bilder ersetzen","<p>Das Video wird mit demselben Song und Thema neu gemacht. Die markierten Bilder werden ersetzt und künftig nicht mehr verwendet; die übrigen bleiben möglichst erhalten.</p>"+
    "<form action='"+esc(url.pathname)+"' method='POST'><input type='hidden' name='confirmation' value='"+confirmation+"'>"+rows+
    "<hr><label><input type='checkbox' name='consent' value='yes' required> Ich möchte dieses Video ohne die markierten Bilder neu erstellen lassen.</label>"+
    "<button type='submit'>Video neu machen</button></form><p><small>Ein Link-Aufruf allein löst nichts aus. Der jetzige Entwurf wird durch den neuen ersetzt.</small></p>");
}
function issuePayload(body){
  const start="<!-- CARLECOOL_APPROVAL_JSON\n",end="\nEND_CARLECOOL_APPROVAL_JSON -->";
  if(!body||body.split(start).length!==2||body.split(end).length!==2)throw Error("Missing review metadata");
  return JSON.parse(body.split(start)[1].split(end)[0]);
}
// Song clicks (audit, 13 Dec): the bio link per platform points here. Aggregated count per day,
// platform and optional track; no IP, user agent, cookie or referrer is stored. Known link
// preview bots are not counted. The redirect target is fixed by configuration (allow-listed hosts).
const goRoute=/^\/go\/(tt|ig|yt|bio)(?:\/([0-9]{1,20}))?\/?$/;
const statsRoute=/^\/go-stats\/(\d{10})\/([0-9a-f]{64})$/;
const SONG_HOSTS=new Set(["open.spotify.com","soundcloud.com","music.apple.com"]);
const DEFAULT_SONG_URL="https://open.spotify.com/artist/6qRtXVU6f3xhlmxTgwgoPy";
const BOTS=/bot|crawler|spider|preview|facebookexternalhit|slurp|embed|fetch|curl|python|headless/i;
function songTarget(env){
  try{const u=new URL(env.SONG_LINK_URL||DEFAULT_SONG_URL);if(u.protocol==="https:"&&SONG_HOSTS.has(u.hostname))return u.href;}catch(_e){}
  return DEFAULT_SONG_URL;
}
// Audit, 13 Dec: /go-stats answered HTTP 500 — the song_clicks table had never been created in
// D1 (schema.sql was not re-run after the click counter shipped). The worker now creates the
// table itself (idempotent, once per isolate) and answers a database error with JSON, not a crash.
const SONG_TABLE="CREATE TABLE IF NOT EXISTS song_clicks (day TEXT NOT NULL, platform TEXT NOT NULL CHECK(platform IN ('tt','ig','yt','bio')), track TEXT NOT NULL DEFAULT '', clicks INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(day, platform, track))";
const songTableReady=new WeakSet();
async function ensureSongTable(env){
  if(songTableReady.has(env.DB))return;
  await env.DB.prepare(SONG_TABLE).run();
  songTableReady.add(env.DB);
}
async function songClick(request,env,m){
  if(request.method==="GET"&&env.DB&&!BOTS.test(request.headers.get("User-Agent")||"")){
    try{
      await ensureSongTable(env);
      await env.DB.prepare("INSERT INTO song_clicks(day,platform,track,clicks) VALUES(?,?,?,1) ON CONFLICT(day,platform,track) DO UPDATE SET clicks=clicks+1")
        .bind(new Date().toISOString().slice(0,10),m[1],m[2]||"",).run();
    }catch(_e){console.error("CarleCool click count failed");}
  }
  return new Response(null,{status:302,headers:{"Location":songTarget(env),"Cache-Control":"no-store","Referrer-Policy":"no-referrer"}});
}
async function songStats(env,m){
  const now=Math.floor(Date.now()/1000);
  if(Number(m[1])<now||Number(m[1])>now+3600||!(await verify(env,"go-stats/"+m[1],m[2])))
    return new Response("forbidden",{status:403,headers:{"Cache-Control":"no-store"}});
  const since=new Date(Date.now()-120*86400e3).toISOString().slice(0,10);
  try{
    await ensureSongTable(env);
    const rows=(await env.DB.prepare("SELECT day,platform,track,clicks FROM song_clicks WHERE day>=? ORDER BY day").bind(since).all()).results||[];
    return new Response(JSON.stringify({rows}),{headers:{"Content-Type":"application/json","Cache-Control":"no-store"}});
  }catch(_e){
    console.error("CarleCool click stats failed");
    return new Response(JSON.stringify({error:"database"}),{status:503,headers:{"Content-Type":"application/json","Cache-Control":"no-store"}});
  }
}
// Audit, 13 Dec: the decision is reserved in D1 BEFORE the GitHub comment (first writer wins).
// When the comment then fails, the reservation used to stay and the draft was blocked for good.
// Now the worker asks GitHub whether the comment exists: yes = done; no = the reservation is
// released and the same link works again; GitHub unreachable = "Status ungeklärt" as before
// (never a blind second comment).
async function settleFailedComment(env,issue,comment,reservedAt,action){
  let list;
  try{
    list=await github(env,"issues/"+issue+"/comments?per_page=100&since="+new Date((reservedAt-120)*1000).toISOString());
  }catch(_error){return "unknown"}
  if(!Array.isArray(list))return "unknown";
  if(list.some(c=>String(c?.body||"").trim()===comment))return "posted";
  await env.DB.prepare("DELETE FROM used_approvals WHERE issue=? AND created_at=? AND action=?")
    .bind(Number(issue),reservedAt,action).run();
  return "released";
}
// Owner, 14 Dec: GitHub dropped most timed runs of the repo (one of seven fired). A Cloudflare
// Cron Trigger (free) dispatches the regular slot run; the guard in the workflow decides whether
// a slot is due and undelivered, so extra or doubled triggers make no Reel and no mail.
async function dispatchSlotRun(env){
  if(!/^[a-z0-9_.-]+\/[a-z0-9_.-]+$/i.test(env.GITHUB_REPOSITORY||""))throw Error("config-repository");
  const token=env.GITHUB_DISPATCH_TOKEN||env.GITHUB_APPROVAL_TOKEN;
  if(typeof token!=="string"||!token.trim())throw Error("config-token");
  const r=await fetch("https://api.github.com/repos/"+env.GITHUB_REPOSITORY+"/actions/workflows/daily-reel.yml/dispatches",
    {method:"POST",redirect:"manual",headers:{"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json",
      "X-GitHub-Api-Version":"2022-11-28","User-Agent":"CarleCool-Scheduler","Content-Type":"application/json"},
     body:JSON.stringify({ref:"main",inputs:{slot_run:true}})});
  if(r.status!==204)throw Error("github-http-"+r.status);
  return true;
}
export {dispatchSlotRun};
export default {async scheduled(_event,env,ctx){
  ctx.waitUntil(dispatchSlotRun(env).catch(e=>console.error("CarleCool scheduler",String(e&&e.message||e))));
},
async fetch(request,env){
  const url=new URL(request.url);
  const go=url.pathname.match(goRoute);
  if(go)return songClick(request,env,go);
  const stats=url.pathname.match(statsRoute);
  if(stats&&request.method==="GET"&&env.DB)return songStats(env,stats);
  const parts=url.pathname.match(route);
  if(!parts)return page("Link ungültig","<p>Ungültige Freigabe.</p>",404);
  if(!["GET","POST"].includes(request.method))return page("Nicht erlaubt","<p>Nur GET und POST sind erlaubt.</p>",405);
  if(!env.DB)return page("Nicht eingerichtet","<p>Cloudflare D1 ist nicht verbunden.</p>",503);
  const [,issue,run,sha,choice,expiry,mac]=parts;
  const now=Math.floor(Date.now()/1000);
  if(Number(expiry)<now||Number(expiry)>now+49*3600)return page("Abgelaufen","<p>Dieser Link ist nicht mehr gültig.</p>",410);
  if(!(await verify(env,"review/"+issue+"/"+run+"/"+sha+"/"+choice+"/"+expiry,mac)))return page("Ungültiger Link","<p>Signatur ungültig.</p>",403);
  let phase="d1-read";
  try{
    const existing=await env.DB.prepare("SELECT action FROM used_approvals WHERE issue=?").bind(Number(issue)).first();
    if(existing)return page("Bereits entschieden","<p>Dieser Entwurf wurde bereits bearbeitet.</p>",409);
    phase="github-issue-get";
    let item;
    try {
      item=await github(env,"issues/"+issue);
    } catch (error) {
      if (error?.message==="github-http-410")
        return page("Entwurf gelöscht","<p>Der zugehörige GitHub-Freigabeentwurf wurde bereits gelöscht. Dieser alte E-Mail-Link kann nicht mehr verwendet werden. Es wurde keine neue Veröffentlichung ausgelöst.</p>",410);
      throw error;
    }
    if(item.state!=="open"||item.pull_request||!(item.labels||[]).some(x=>x.name==="carlecool-review"))
      return page("Geschlossen","<p>Dieser Entwurf ist nicht mehr freigegeben.</p>",409);
    phase="issue-payload";
    const approved=issuePayload(item.body);
    if(Number(approved.run_id)!==Number(run)||approved.sha256!==sha)
      return page("Falsches Video","<p>Die Videoidentität stimmt nicht überein.</p>",409);
    if(!choiceName(choice)&&!choice.startsWith("replace-"))return page("Link ungültig","<p>Ungültige Freigabe.</p>",404);
    const replacing=choice.startsWith("replace-");
    const deleting=choice.startsWith("discard");
    const payload="review/"+issue+"/"+run+"/"+sha+"/"+choice+"/"+expiry;
    const confirmation=await confirmationToken(env,payload);
    const clips=(replacing||deleting)?usedClips(approved):[];
    const clicked=replacing?Number(choice.slice(8)):-1;
    if(replacing&&!clips.some(x=>x.n===clicked))
      return page("Bild nicht gefunden","<p>Dieses Bild gehört nicht (mehr) zu diesem Video.</p>",409);
    if(request.method==="GET"){
      if(replacing)return replacePage(url,confirmation,clips,clicked);
      const detail=deleting?"Der Entwurf wird verworfen und die Freigabe geschlossen. Die E-Mail-Kopie bleibt in deinem Postfach.":
        "Das geprüfte Reel wird nach Bestätigung zur ausgewählten Plattform weitergeleitet.";
      const consent=deleting?"Ich möchte diesen Entwurf verwerfen.":
        "Ich habe das Video geprüft und stimme der öffentlichen Veröffentlichung ausdrücklich zu.";
      return page(deleting?"Video ablehnen":"Freigabe bestätigen","<p><strong>"+esc(choiceName(choice))+"</strong></p><p>"+esc(detail)+
        "</p><form action='"+esc(url.pathname)+"' method='POST'><input type='hidden' name='confirmation' value='"+confirmation+"'>"+
        (deleting?rejectionForm(choice,clips):"")+"<label><input type='checkbox' name='consent' value='yes' required> "+
        esc(consent)+"</label><button type='submit'>"+esc(deleting?"Ablehnen und Feedback senden":"Jetzt Veröffentlichung freigeben")+
        "</button></form><p><small>Ein Link-Aufruf allein löst nichts aus.</small></p>");
    }
    // Browser / mail webviews may omit, send "null", or rewrite Origin and
    // Sec-Fetch-Site on an otherwise valid first-party form submission.
    // These headers are not authenticated evidence of the submitter. Instead,
    // require the purpose-bound HMAC generated only by the signed GET page,
    // explicit consent, an unexpired signed URL, and single-use D1 reservation.
    // Cross-site forms without the independent secret-derived token cannot act.
    const contentType=(request.headers.get("Content-Type")||"").toLowerCase();
    if(!contentType.startsWith("application/x-www-form-urlencoded"))
      return page("Ungültige Anfrage","<p>Bitte die Bestätigungsseite verwenden.</p>",403);
    const form=await request.formData();
    const supplied=String(form.get("confirmation")||"");
    if(!(await verify(env,"form-confirm/v1/"+payload,supplied)))
      return page("Ungültige Anfrage","<p>Bitte die Bestätigungsseite erneut öffnen.</p>",403);
    if(form.get("consent")!=="yes")return page("Zustimmung fehlt","<p>Bitte zustimmen.</p>",400);
    let comment=commands[choice]||(deleting?"/reject":undefined);
    const selected=[...new Set(form.getAll("reason").map(String))];
    if(selected.some(code=>!deleting||!Object.hasOwn(reasons,code)) ||
       (selected.includes("fast") && selected.includes("slow")))
      return page("Auswahl prüfen","<p>Bitte zurückgehen und die Gründe prüfen. Nur eine Schnittrichtung auswählen.</p>",400);
    const sceneSet=new Set(clips.map(x=>x.n));
    const scenes=[...new Set(form.getAll("scene").map(String))];
    if(scenes.length&&(!deleting||scenes.length>10||!scenes.every(v=>/^[0-9]{1,2}$/.test(v)&&sceneSet.has(Number(v)))))
      return page("Auswahl prüfen","<p>Bitte zurückgehen und die Szenen prüfen.</p>",400);
    // owner, 14 Dec: every rejection names at least one reason (the learning loop had 8 of 34)
    if(deleting && !selected.length)
      return page("Grund fehlt","<p>Bitte zurückgehen und mindestens einen Grund ankreuzen (notfalls „Anderer Grund“).</p>",400);
    if(deleting && selected.length)comment="/reject "+selected.join(" ");
    if(deleting && scenes.length)comment+=" scenes="+scenes.map(Number).sort((a,b)=>a-b).join(",");
    if(replacing){
      const allowed=new Set(clips.map(x=>x.n));
      const chosen=[...new Set(form.getAll("clip").map(String))];
      if(!chosen.length||chosen.length>10||!chosen.every(v=>/^[0-9]{1,2}$/.test(v)&&allowed.has(Number(v))))
        return page("Auswahl ungültig","<p>Bitte mindestens ein Bild dieses Videos auswählen.</p>",400);
      if(chosen.length>=clips.length)
        return page("Zu viele Bilder","<p>Mindestens ein Bild muss bleiben – sonst bitte „Ablehnen“ wählen.</p>",400);
      comment="/revise replace "+chosen.map(Number).sort((a,b)=>a-b).join(",");
    }
    // Atomic first-writer-wins. No retry after uncertain GitHub response.
    phase="d1-reserve";
    const action=(replacing||deleting)?"discard":choice;
    const reserved=await env.DB.prepare("INSERT OR IGNORE INTO used_approvals(issue,run_id,sha256,action,created_at) VALUES(?,?,?,?,?)")
      .bind(Number(issue),Number(run),sha,action,now).run();
    if(reserved.meta?.changes!==1)return page("Bereits entschieden","<p>Dieser Entwurf wurde bereits bearbeitet.</p>",409);
    phase="github-comment-post";
    try{
      await github(env,"issues/"+issue+"/comments",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({body:comment})});
    }catch(error){
      phase="github-comment-settle";
      const outcome=await settleFailedComment(env,issue,comment,now,action);
      if(outcome==="released")return page("Nicht übermittelt","<p>GitHub hat die Entscheidung nicht angenommen. Es wurde nichts ausgelöst; der Link ist wieder frei – bitte in ein paar Minuten erneut öffnen.</p>",503);
      if(outcome!=="posted")throw error;
    }
    if(replacing)return page("Wird neu gemacht","<p>Der Auftrag wurde an GitHub weitergegeben. Das neue Video kommt in etwa 10–20 Minuten als neue Freigabe-Mail.</p>");
    return page("Entscheidung übermittelt","<p>"+esc(choiceName(choice)||"Entscheidung")+" wurde an GitHub weitergegeben.</p><p>"+
      (deleting?"Ablehnung übermittelt. "+selected.map(code=>esc(reasons[code])).join(" · "):
      "Der Veröffentlichungsworkflow verarbeitet deine Entscheidung. Bitte den tatsächlichen Plattformstatus prüfen.")+"</p>");
  }catch(error){
    // Never log signed URLs, hashes, approval tokens, authorization headers, or response bodies.
    // Keep diagnostic output to an allowlisted stage and an optional GitHub HTTP status.
    const diagnostic=String(error?.message||"");
    const code=/^(config-repository|config-token|github-network|github-response-json|github-http-[1-5][0-9]{2})$/.test(diagnostic)
      ? diagnostic : "internal";
    console.error("CarleCool approval diagnostic", {phase, code});
    return page("Status ungeklärt","<p>Die Weitergabe konnte nicht bestätigt werden. Bitte den GitHub-Workflow prüfen und nicht blind erneut freigeben.</p>",502);
  }
}};
