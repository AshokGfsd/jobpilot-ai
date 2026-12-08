"use client";
import {useEffect,useState} from "react";
import Link from "next/link";
import {Bell,Check,Cpu,RefreshCw} from "lucide-react";
import {api} from "@/lib/api";
import {pretty,date,type ModelsInfo,type Values} from "@/lib/domain";
import {templates,templateLabel} from "./career";
import {Head,Empty,Facts,Field,Load,useData,useAction} from "./shared";
import {Button} from "./ui/button";
import {BrowserBridge} from "./browser-bridge";

interface Provider {name:string;board:string|null;capability:string;supports_feed:boolean;error?:string;last_sync?:string;kind?:string;documentation?:string;mcp_status?:string;connection_state?:string;oauth_supported?:boolean;oauth_ready?:boolean;oauth_state?:string|null}

export function Providers(){
  const res=useData<Provider[]>("/providers");const [notice,setNotice]=useState("");
  useEffect(()=>{const value=new URLSearchParams(window.location.search).get("oauth");if(value){setNotice(value==="connected"?"Account authorized. Discovery will verify job access.":value==="denied"?"Authorization cancelled.":"Authorization did not complete. Reconnect from the source card.");window.history.replaceState(null,"",window.location.pathname);}},[]);
  return <><Head title="Job source connections" subtitle="Connect official public MCP sources in one click. Search-only access; no account passwords are collected. Other sources require their documented authorization."/><div className="toolbar"><Button variant="outline" onClick={res.reload}><RefreshCw size={15}/>Refresh connections</Button></div>{notice&&<p role="status" className="feedback">{notice}</p>}<BrowserBridge/><Load resource={res}>{items=>items.length?<div className="provider-grid">{items.map(p=><ProviderCard key={p.name} p={p} reload={res.reload}/>)}</div>:<Empty title="No job providers available" href="/jobs/import" action="Import a job">Import a job posting directly while provider feeds are unavailable.</Empty>}</Load></>;
}

function ProviderCard({p,reload}:{p:Provider,reload:()=>void}){
  const act=useAction(),[board,setBoard]=useState(p.board||"");
  useEffect(()=>{setBoard(p.board||"");},[p.board]);
  if(p.kind)return <McpSourceCard p={p} reload={reload}/>;
  return <article className="panel"><div className="panel-title"><h2>{p.name}</h2><span className="mini-dot" data-on={Boolean(p.board)} role="img" aria-label={p.board?"Configured":"Not configured"}/></div><p className="pill">{p.capability}</p>{p.kind&&<><p className="muted">{p.kind==="public"?"Official public MCP":p.kind==="restricted"?"Official restricted MCP":p.kind==="key"?"Official key-based MCP":"Community MCP"} · {p.mcp_status}</p>{p.documentation&&<a href={p.documentation} target="_blank" rel="noreferrer">Connector documentation</a>}</>}{p.supports_feed?<><form onSubmit={e=>{e.preventDefault();void act.run(async()=>{await api("/providers/"+p.name,"PUT",{board});reload();},"Provider board saved.");}}><Field label={(p.kind||["Jooble","Google Jobs"].includes(p.name))?"Automatic search: profile":p.name==="Remotive"?"Category: software-dev":p.name==="Adzuna"?"Country code: in, gb, us":"Public board identifiers (comma-separated)"}><input required maxLength={120} value={board} onChange={e=>setBoard(e.target.value)}/></Field><div className="toolbar"><Button variant="outline" disabled={act.busy||board===(p.board||"")}>Save board</Button><Button type="button" variant="outline" disabled={!p.board||act.busy} onClick={()=>void act.run(async()=>{try{await api("/providers/"+p.name+"/sync","POST");}finally{reload();}},"Provider synced.")}><RefreshCw size={14}/>Sync</Button></div></form><small>Last sync {date(p.last_sync)}</small>{p.error&&<p className="feedback error">{p.error}</p>}</>:<Link className="text-link" href="/jobs/import">Import a posting</Link>}{act.feedback}</article>;
}

function McpSourceCard({p,reload}:{p:Provider;reload:()=>void}){
  const act=useAction();
  const connected=Boolean(p.board);
  const signedIn=p.oauth_state==="authorized";
  const login=()=>void act.run(async()=>{const r=await api<{authorization_url:string}>("/oauth/"+encodeURIComponent(p.name)+"/start","POST");window.location.assign(r.authorization_url);});
  const path="/providers/"+encodeURIComponent(p.name);
  const state=p.connection_state==="connected"?"Connected":p.connection_state==="awaiting_sync"?"Awaiting first sync":p.connection_state==="error"?"Needs attention":p.connection_state==="blocked"?"Authorization required":"Not connected";
  const action=(op:string)=>void act.run(async()=>{await api(path+"/"+op,"POST");reload();},op==="disconnect"?"Disconnected. Saved jobs retained.":"Discovery queued. Check last sync for live verification.");
  return <article className="panel"><div className="panel-title"><h2>{p.name}</h2><span className="pill">{state}</span></div>
    <p>{p.kind==="public"?"Official MCP · No login required":p.kind==="restricted"?"Official MCP · Supported client only":p.kind==="key"?"Official MCP · API-key authorization":"Community MCP · Authorized hosting required"}</p>
    <p className="muted">{signedIn?"Account authorized · Search access verified on synchronization":p.mcp_status}</p>
    {["Jobicy","Himalayas","Headcount Labs"].includes(p.name)&&<p className="muted">Full-description enrichment when supported by the live schema. Missing or incomplete descriptions remain excerpts.</p>}
    {p.name==="LinkedIn"&&<p className="muted">Optional private Docker connector. Browser session, not OAuth. Use the server setup guide after verifying platform permission.</p>}
    {p.name==="LinkedIn"&&<a className="text-link" href="https://github.com/AshokGfsd/jobpilot-ai/blob/chatgpt/jobpilot-hardening/LINKEDIN_SETUP.md" target="_blank" rel="noreferrer">Docker setup and sign-in guide</a>}
    {p.oauth_supported&&<p className="muted">{signedIn?"Signed in":p.oauth_state==="pending"||p.oauth_state==="exchanging"?"Login pending":p.oauth_state==="expired"||p.oauth_state==="error"?"Reconnect account":"Account login available"}{p.name==="TheirStack"||p.name==="Headcount Labs"?" · Authenticated searches may use your account credits.":""}</p>}
    <div className="toolbar">
      {p.oauth_supported&&(!signedIn||p.connection_state==="error")&&<Button disabled={act.busy||!p.oauth_ready} onClick={login}>{signedIn||p.oauth_state==="expired"||p.oauth_state==="error"?"Reconnect account":"Sign in & authorize"}</Button>}
      {p.oauth_supported&&!p.oauth_ready&&<p className="muted">Configure the trusted HTTPS workspace URL to enable browser login.</p>}
      {p.supports_feed&&!connected&&!p.oauth_supported&&<Button disabled={act.busy} onClick={()=>action("connect")}>Connect & start discovery</Button>}
      {p.oauth_supported&&p.kind==="public"&&p.supports_feed&&(!connected||(!signedIn&&p.oauth_state!=="not_connected"))&&<Button variant="outline" disabled={act.busy} onClick={()=>action("connect-public")}>Connect without login</Button>}
      {p.supports_feed&&connected&&<Button disabled={act.busy} onClick={()=>action("connect")}><RefreshCw size={14}/>Queue discovery</Button>}
      {(connected||signedIn||p.oauth_state==="pending"||p.oauth_state==="exchanging"||p.oauth_state==="error"||p.oauth_state==="expired")&&<Button variant="outline" disabled={act.busy} onClick={()=>action("disconnect")}>Disconnect</Button>}
      {p.documentation&&<a className="text-link" href={p.documentation} target="_blank" rel="noreferrer">Authorization guide</a>}
    </div>
    <small>Last successful sync: {date(p.last_sync)}</small>{p.error&&<p className="feedback error">{p.error}</p>}{act.feedback}
  </article>;
}

type Run={id:number;action:string;status:string;result:string;created_at:string};
type State={state:string;rules:Values;runs:Run[];next_run?:string};
const workflows=["discovery","matching","resumes","interviews","applications"];
const arrayFields=["preferred_roles","preferred_locations","company_blacklist","title_blacklist"];

export function Automation(){
  const res=useData<State>("/automation"),controlAction=useAction(),retryAction=useAction();
  async function control(op:string){await api("/automation/"+op,"POST");res.reload();}
  return <><Head title="Automation center" subtitle="Schedule discovery and preparation for your career workspace."><Button variant="outline" onClick={res.reload}><RefreshCw size={15}/>Refresh</Button></Head>{controlAction.feedback}<Load resource={res}>{s=><><section className="panel"><div className="panel-title"><h2>Schedule controls</h2><span className="pill">{pretty(s.state)}</span></div><div className="toolbar">{["start","pause","stop","emergency-stop"].map(op=><Button key={op} disabled={controlAction.busy} variant={op==="emergency-stop"?"destructive":op==="start"?"default":"outline"} onClick={()=>void controlAction.run(()=>control(op))}>{pretty(op)}</Button>)}</div>{s.state==="running"&&s.next_run&&<p>Next scheduled run {new Date(s.next_run).toLocaleString()}</p>}</section><Rules rules={s.rules} reload={res.reload}/>
    <section className="panel"><h2>Run a workflow</h2><div className="chips">{workflows.map(op=><Button key={op} variant="outline" disabled={controlAction.busy||["paused","emergency-stop"].includes(s.state)} onClick={()=>void controlAction.run(()=>control(op))}>{pretty(op)}</Button>)}</div></section>
    <section className="panel"><h2>Task history</h2>{retryAction.feedback}{s.runs.length?<ul className="rows">{s.runs.map(r=><li key={r.id}><div><b>{pretty(r.action)}</b><small>{date(r.created_at)} · {pretty(r.status)}</small><p>{r.result}</p></div>{r.status==="failed"&&r.action!=="applications"&&<Button disabled={retryAction.busy} variant="outline" onClick={()=>void retryAction.run(()=>control("retry/"+r.id))}>Retry</Button>}</li>)}</ul>:<Empty title="No automation runs yet">Start the schedule or run a workflow to record a task.</Empty>}</section></>}</Load></>;
}

function Rules({rules,reload}:{rules:Values;reload:()=>void}){
  const act=useAction();
  const currentTemplate=String(rules.resume_template??"");
  const defaultTemplate=templates.includes(currentTemplate)?currentTemplate:"software-engineer";
  return <form key={JSON.stringify(rules)} className="panel" onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);const fields=Object.fromEntries(f);const body:Values={...rules,...fields};for(const k of ["interval_hours","minimum_score","daily_limit","start_hour","end_hour"])body[k]=Number(f.get(k));for(const k of arrayFields)body[k]=String(f.get(k)||"").split(",").map(t=>t.trim()).filter(Boolean);for(const k of ["providers","actions"])body[k]=f.getAll(k);void act.run(async()=>{await api("/automation/rules","PUT",body);reload();},"Schedule settings saved.");}}><h2>Schedule settings</h2><div className="form-grid">{Object.entries({interval_hours:"Discovery interval (hours)",minimum_score:"Minimum match (%)",daily_limit:"Daily application limit",timezone:"Time zone",start_hour:"Working hours start (0–23)",end_hour:"Working hours end (1–24)"}).map(([k,l])=><Field key={k} label={l}><input required name={k} type={k==="timezone"?"text":"number"} defaultValue={String(rules[k]??"")}/></Field>)}<Field label="Resume template"><select name="resume_template" defaultValue={defaultTemplate}>{templates.map(t=><option key={t} value={t}>{templateLabel(t)}</option>)}</select></Field><Field label="Application mode"><select name="mode" defaultValue={String(rules.mode)}><option value="approval">Approval required</option><option value="manual">Manual</option><option value="automatic">Authorized automatic (requires configured gateway)</option></select></Field>{arrayFields.map(k=><Field key={k} label={pretty(k)+" (comma-separated)"}><input name={k} defaultValue={(rules[k] as string[]??[]).join(", ")}/></Field>)}</div><p className="muted">External automated submission is disabled unless an authorized adapter is configured; applications remain queued for manual confirmation.</p>{Object.entries({providers:["Greenhouse","Lever","Ashby","Remotive","Adzuna","Jobicy","Jooble","Google Jobs","Youth4work","Workable","Himalayas","Dice","Headcount Labs","TheirStack","LinkedIn","Naukri","Foundit","JobSpy"],actions:workflows}).map(([k,opts])=><fieldset className="checks" key={k}><legend>{pretty(k)}</legend>{opts.map(o=><label key={o}><input type="checkbox" name={k} value={o} defaultChecked={(rules[k] as string[]??[]).includes(o)}/>{pretty(o)}</label>)}</fieldset>)}{act.feedback}<Button disabled={act.busy}>Save schedule settings</Button></form>;
}

export function Settings(){
  const res=useData<Values>("/settings"),act=useAction(),modelAct=useAction();
  const [modelsInfo,setModelsInfo]=useState<ModelsInfo|null>(null);
  const [ollamaModel,setOllamaModel]=useState("");
  const [embeddingModel,setEmbeddingModel]=useState("");
  const [targetField,setTargetField]=useState<"ollama_model"|"ollama_embedding_model">("ollama_model");

  useEffect(()=>{
    if(res.data){
      setOllamaModel(String(res.data.ollama_model??""));
      setEmbeddingModel(String(res.data.ollama_embedding_model??""));
    }
  },[res.data]);

  function checkOllama(){
    void modelAct.run(async()=>{
      setModelsInfo(null);
      const info=await api<ModelsInfo>("/models");
      if(info.available===false||info.error){
        throw new Error(info.error||"Ollama is offline. Check the service and installed models.");
      }
      setModelsInfo(info);
    });
  }

  function pickModel(model:string){
    if(targetField==="ollama_embedding_model"){setEmbeddingModel(model);}
    else{setOllamaModel(model);}
  }

  return <><Head title="Settings" subtitle="Configure local models and job matching for your workspace."/><Load resource={res}>{s=><form key={JSON.stringify(s)} className="panel" onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);const weights=Object.fromEntries(Object.keys(s.scoring_weights as Values).map(k=>[k,Number(f.get(k))]));void act.run(async()=>{await api("/settings","PATCH",{ollama_model:ollamaModel,ollama_embedding_model:embeddingModel,language:f.get("language"),scoring_weights:weights,use_models:f.has("use_models"),minimum_score:Number(f.get("minimum_score")),daily_limit:Number(f.get("daily_limit")),application_mode:f.get("application_mode")});res.reload();},"Settings saved.");}}><h2>Local intelligence</h2><div className="form-grid"><Field label="Ollama model"><input name="ollama_model" required value={ollamaModel} onChange={e=>setOllamaModel(e.target.value)}/></Field><Field label="Ollama embedding model"><input name="ollama_embedding_model" required value={embeddingModel} onChange={e=>setEmbeddingModel(e.target.value)}/></Field><Field label="Practice language"><select name="language" defaultValue={String(s.language)}><option value="en">English</option><option value="ta">தமிழ்</option><option value="tanglish">Tanglish</option></select></Field><Field label="Default application mode"><select name="application_mode" defaultValue={String(s.application_mode)}><option value="approval">Approval required</option><option value="manual">Manual</option><option value="automatic">Authorized automatic (disabled in this environment)</option></select></Field><Field label="Minimum match score"><input type="number" min={0} max={100} name="minimum_score" defaultValue={Number(s.minimum_score)}/></Field><Field label="Daily application limit"><input type="number" min={0} max={100} name="daily_limit" defaultValue={Number(s.daily_limit)}/></Field></div>
    <p className="muted">Minimum match score and daily application limit set workspace defaults; Automation center rules govern scheduled runs. External automated submission is disabled unless an authorized adapter is configured.</p>
    <div className="toolbar"><Button type="button" variant="outline" disabled={modelAct.busy} onClick={checkOllama}><Cpu size={15}/>{modelAct.busy?"Checking models…":"Check Ollama models"}</Button>
    {modelsInfo&&Array.isArray(modelsInfo.models)&&modelsInfo.models.length>0&&<div className="tabs" role="group" aria-label="Target model field"><button type="button" aria-pressed={targetField==="ollama_model"} onClick={()=>setTargetField("ollama_model")}>Select chat model</button><button type="button" aria-pressed={targetField==="ollama_embedding_model"} onClick={()=>setTargetField("ollama_embedding_model")}>Select embedding model</button></div>}</div>
    {modelAct.feedback}
    {modelsInfo&&(Array.isArray(modelsInfo.models)&&modelsInfo.models.length?<div className="disclosure"><h3>Installed Ollama models</h3><p className="muted">Click a model to populate {targetField==="ollama_embedding_model"?"Ollama embedding model":"Ollama model"}.</p><div className="chips">{modelsInfo.models.map(m=>{const active=targetField==="ollama_embedding_model"?embeddingModel===m:ollamaModel===m;return <button type="button" key={m} className="button secondary" aria-pressed={active} onClick={()=>pickModel(m)}>{m}</button>;})}</div></div>:<div role="status" className="feedback">Ollama is reachable, but no local models are installed yet.</div>)}
    <label className="check"><input type="checkbox" name="use_models" defaultChecked={s.use_models!==false}/>Use local models for match analysis</label><h2>Scoring weights</h2><p className="muted">The seven weights must add up to 100.</p><div className="form-grid">{Object.entries(s.scoring_weights as Values).map(([k,v])=><Field key={k} label={pretty(k)+" (%)"}><input type="number" required min={0} max={100} name={k} defaultValue={Number(v)}/></Field>)}</div>{act.feedback}<Button disabled={act.busy}>Save settings</Button></form>}</Load></>;
}

export function Records({kind}:{kind:"activity"|"notifications"}){
  const res=useData<Values[]>("/"+kind),act=useAction();const notifications=kind==="notifications";
  return <><Head title={notifications?"Notifications":"Agent activity"} subtitle={notifications?"Updates on matches, applications, and scheduled actions.":"Recorded operations in this workspace."}><Button variant="outline" onClick={res.reload}><RefreshCw size={16}/>Refresh</Button></Head>{act.feedback}<section className="panel"><Load resource={res}>{rows=>rows.length?<ul className="rows">{rows.map(r=><li key={String(r.id)}><span className="empty-icon">{notifications?<Bell size={17}/>:<Check size={17}/>}</span><div><b>{String(r.message??pretty(String(r.action)))}</b><small>{date(String(r.created_at))}</small></div>{notifications&&!r.is_read&&<Button disabled={act.busy} variant="outline" onClick={()=>void act.run(async()=>{await api("/notifications/"+r.id+"/read","POST");res.reload();})}>Mark read</Button>}</li>)}</ul>:<Empty title={notifications?"No notifications yet":"No activity recorded"}/>}</Load></section></>;
}

export function SkillGaps(){const res=useData<{roadmap:unknown[]}>("/skill-gaps");return <><Head title="Skill gap analysis" subtitle="Learning priorities based on skills missing across matched roles."/><section className="panel"><h2>Learning roadmap</h2><Load resource={res}>{d=>d.roadmap.length?<Facts value={d.roadmap}/>:<Empty title="No skill gaps identified" href="/jobs" action="Review jobs">Calculate matches to see recurring requirements.</Empty>}</Load></section></>;}
