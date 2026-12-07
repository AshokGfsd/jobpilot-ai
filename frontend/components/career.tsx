"use client";
import {Suspense,useEffect,useState} from "react";
import Link from "next/link";
import {useRouter,useSearchParams} from "next/navigation";
import {ChevronRight,ExternalLink,Plus,Target} from "lucide-react";
import {api} from "@/lib/api";
import {date,filterJobs,pretty,safeUrl,type Job,type Resume,type Values} from "@/lib/domain";
import {Empty,Facts,Field,Head,Load,Pager,useAction,useData} from "./shared";
import {Button} from "./ui/button";
export {Applications,ApplicationDetail} from "./applications";

function JobImport(){
  const [channel,setChannel]=useState("description");const action=useAction(),router=useRouter();
  return <><Head title="Import a job" subtitle="Save a posting or import a job alert email."/><section className="panel"><div className="tabs">{["description","email"].map(c=><button type="button" key={c} aria-pressed={channel===c} onClick={()=>setChannel(c)}>{c==="email"?"Job alert email":"Job description"}</button>)}</div>
  <form key={channel} onSubmit={e=>{e.preventDefault();const data=Object.fromEntries(new FormData(e.currentTarget));void action.run(async()=>{const body=channel==="email"?data:{...data,skills:String(data.skills).split(",").map(s=>s.trim()).filter(Boolean)};const result=await api<Job>(channel==="email"?"/jobs/email":"/jobs","POST",body);router.push(result.id?"/jobs/"+result.id:"/jobs");});}}>
  {channel==="email"?<Field label="Raw job alert email"><textarea rows={12} name="raw_email" required/></Field>:<><div className="form-grid">{["title","company","location","url","skills"].map(f=><Field key={f} label={f==="url"?"Posting URL (HTTPS)":f==="skills"?"Required skills (comma-separated)":pretty(f)}><input name={f} type={f==="url"?"url":"text"} required={["title","company"].includes(f)}/></Field>)}</div><Field label="Job description"><textarea name="description" rows={8} required/></Field></>}{action.feedback}<Button disabled={action.busy}><Plus size={16}/>{action.busy?"Importing…":"Save job"}</Button></form></section></>;
}
function JobsInner({recommended}:{recommended:boolean}){
  const searchParams=useSearchParams();
  const minParam=recommended&&searchParams.get("min")==="80"?80:65;
  const res=useData<Job[]>("/jobs"),[query,setQuery]=useState(""),[sort,setSort]=useState(recommended?"score":"newest"),[page,setPage]=useState(0),[minScore,setMinScore]=useState<65|80>(minParam);
  useEffect(()=>{setMinScore(minParam);setPage(0);},[minParam,recommended]);
  return <><Head title={recommended?"Recommended jobs":"Job discovery"} subtitle={recommended?`Jobs scoring ${minScore} or higher against your latest approved profile.`:"Imported postings and opportunities from your configured providers."}><Button asChild><Link href="/jobs/import"><Plus size={16}/>Import a job</Link></Button></Head><section className="panel">{recommended&&<div className="tabs" role="group" aria-label="Match score threshold"><button type="button" aria-pressed={minScore===65} onClick={()=>{setMinScore(65);setPage(0);}}>Recommended (65%+)</button><button type="button" aria-pressed={minScore===80} onClick={()=>{setMinScore(80);setPage(0);}}>Strong matches (80%+)</button></div>}<div className="toolbar"><input aria-label="Search jobs" placeholder="Search jobs or companies" value={query} onChange={e=>{setPage(0);setQuery(e.target.value);}}/><select aria-label="Sort jobs" value={sort} onChange={e=>{setPage(0);setSort(e.target.value);}}><option value="newest">Newest first</option><option value="score">Highest score</option><option value="company">Company A–Z</option></select></div>
    <Load resource={res}>{rows=>{const filtered=filterJobs(rows,query,recommended,sort,minScore);return filtered.length?<><div className="list">{filtered.slice(page*10,page*10+10).map(j=><Link className="list-row" href={"/jobs/"+j.id} key={j.id}><span className="monogram">{j.company.slice(0,1)}</span><span><b>{j.title}</b><small>{[j.company,j.location].filter(Boolean).join(" · ")}</small></span><span className="pill">{j.match?j.match.score+"% match":"Unscored"}</span><ChevronRight size={17}/></Link>)}</div><Pager page={page} setPage={setPage} count={filtered.length}/></>:<Empty title={query?"No jobs match your search":recommended?(minScore===80?"No strong matches yet":"No recommended jobs yet"):"No jobs saved yet"} href={recommended?"/jobs":"/jobs/import"} action={recommended?"Review discovered jobs":"Import a job"}>{recommended?"Run matching on a job to see how it fits your profile.":"Save a posting with its requirements, company, and application link."}</Empty>;}}</Load></section></>;
}
export function Jobs({recommended,importing}:{recommended:boolean,importing:boolean}){
  if(importing)return <JobImport/>;
  return <Suspense fallback={<p className="loading" role="status">Loading jobs…</p>}><JobsInner recommended={recommended}/></Suspense>;
}
export const templates=["fresher","experienced","software-engineer","full-stack","backend","frontend","ai-ml","custom"];
export const templateLabels:Record<string,string>={fresher:"Fresher",experienced:"Experienced","software-engineer":"Software engineer","full-stack":"Full-stack",backend:"Backend",frontend:"Frontend","ai-ml":"AI / ML",custom:"Custom"};
export const templateLabel=(t:string)=>templateLabels[t]??pretty(t);
export function JobDetail({id}:{id:string}){
  const res=useData<Job>("/jobs/"+id), matchAction=useAction(), resumeAction=useAction(),router=useRouter();
  return <Load resource={res}>{j=><><Head title={j.title} subtitle={[j.company,j.location].filter(Boolean).join(" · ")}>{safeUrl(j.url)&&<Button variant="outline" asChild><a href={safeUrl(j.url)} target="_blank" rel="noreferrer">Open posting<ExternalLink size={15}/></a></Button>}</Head><div className="detail-grid"><div><section className="panel"><h2>Job description</h2><p className="pre">{j.description}</p><div className="chips">{j.skills?.map(s=><span className="pill" key={s}>{s}</span>)}</div></section>
  <section className="panel"><div className="panel-title"><h2>Match analysis</h2><Button variant="outline" disabled={matchAction.busy} onClick={()=>void matchAction.run(async()=>{await api("/jobs/"+id+"/match","POST");res.reload();})}><Target size={15}/>Calculate match</Button></div>{matchAction.feedback}{j.match?<Facts value={j.match}/>:<p className="muted">Compare the job requirements with your approved profile.</p>}</section></div><section className="panel self-start"><h2>Tailored resume</h2><p className="muted">Choose a format for this opportunity.</p><form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void resumeAction.run(async()=>{const r=await api<Resume>("/jobs/"+id+"/resumes","POST",{template:f.get("template"),pages:Number(f.get("pages"))});router.push("/resumes/"+r.id);});}}><Field label="Resume template"><select name="template" defaultValue="software-engineer">{templates.map(t=><option key={t} value={t}>{templateLabel(t)}</option>)}</select></Field><Field label="Length"><select name="pages"><option value="1">One page</option><option value="2">Two pages</option></select></Field>{resumeAction.feedback}<Button disabled={resumeAction.busy}>Generate resume</Button></form><p className="muted">Imported {date(j.created_at)} from {j.source||"manual"}.</p></section></div></>}</Load>;
}
export function Resumes(){
  const res=useData<Resume[]>("/resumes");
  return <><Head title="Resume studio" subtitle="Preview, validate, and export a resume for each role."/><section className="panel"><h2>Generated resumes</h2><Load resource={res}>{rows=>rows.length?<div className="list">{rows.map(r=><Link key={r.id} className="list-row" href={"/resumes/"+r.id}><span><b>{r.title||"Resume "+r.id}</b><small>Profile version {r.profile_version} · {date(r.created_at)}</small></span><span className="pill">{r.approved?"Approved":"Draft"}</span><ChevronRight size={16}/></Link>)}</div>:<Empty title="No resumes generated" href="/jobs" action="Choose a job">Open a job and generate a resume from your approved profile.</Empty>}</Load></section></>;
}
export function ResumeDetail({id}:{id:string}){
  const resource=useData<Resume>("/resumes/"+id);
  return <Load resource={resource}>{r=><ResumeEditor value={r} reload={resource.reload}/>}</Load>;
}
function ResumeEditor({value:r,reload}:{value:Resume,reload:()=>void}){
  const [text,setText]=useState(r.text),action=useAction(),router=useRouter();
  useEffect(()=>{setText(r.text);},[r.id,r.text]);
  const extra=r as unknown as Record<string,unknown>;
  const metadataEntries=Object.entries(extra).filter(([k,v])=>["validation","changes","keyword_coverage","coverage_label"].includes(k)&&v!==undefined&&v!==null&&v!==""&&!(typeof v==="object"&&!Array.isArray(v)&&Object.keys(v as Values).length===0));
  const metadata=Object.fromEntries(metadataEntries);
  return <><Head title={"Resume "+r.id} subtitle={"Based on approved profile version "+r.profile_version}><Link href={"/jobs/"+r.job_id} className="text-link">Open job<ChevronRight size={15}/></Link></Head><div className="detail-grid"><section className="panel"><div className="panel-title"><h2>Resume preview</h2><span className="pill">{r.approved?"Approved":"Draft"}</span></div><Field label="Resume text"><textarea className="resume-text" rows={19} value={text} onChange={e=>setText(e.target.value)}/></Field><div className="toolbar"><Button variant="outline" disabled={action.busy||text===r.text} onClick={()=>void action.run(async()=>{await api("/resumes/"+r.id,"PATCH",{text,approved:false});reload();},"Edits saved.")}>Save edits</Button><Button disabled={action.busy||(r.approved&&text===r.text)} onClick={()=>void action.run(async()=>{const body=text===r.text?{approved:true}:{text,approved:true};await api("/resumes/"+r.id,"PATCH",body);reload();},"Resume validated and approved.")}>Validate and approve</Button></div>{action.feedback}</section>
  <section className="panel self-start"><h2>Application materials</h2><div className="chips">{["pdf","docx","txt"].map(f=><a key={f} className="button secondary" download href={"/api/resumes/"+r.id+"/download?format="+f}>{f.toUpperCase()}</a>)}</div><p>Prepare the application after approving this resume.</p><Button disabled={!r.approved||text!==r.text||action.busy} onClick={()=>void action.run(async()=>{const a=await api<{id:number}>("/jobs/"+r.job_id+"/applications","POST",{resume_id:r.id});router.push("/applications/"+a.id);})}>Prepare application</Button></section></div>
  {r.cover_letter&&<section className="panel"><h2>Cover letter</h2><p className="pre resume-paper">{r.cover_letter}</p></section>}
  <section className="panel"><h2>Validation and changes</h2>{metadataEntries.length?<Facts value={metadata}/>:<p className="muted">Validate and approve this resume to view validation results and keyword coverage.</p>}</section></>;
}
