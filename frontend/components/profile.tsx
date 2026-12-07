"use client";
import {useState} from "react";
import {Download, Plus, Search, Trash2, Upload} from "lucide-react";
import {api} from "@/lib/api";
import {date,pretty,type Profile,type Values} from "@/lib/domain";
import {Empty,Facts,Field,Head,Load,useAction,useData} from "./shared";
import {Button} from "./ui/button";

const groups:Record<string,string[]>={projects:["name","description","technologies","github","url"],experience:["title","company","start_date","end_date","description"],internships:["title","company","start_date","end_date","description"],education:["degree","field","institution","start_date","end_date"],certifications:["name","issuer","date"],achievements:["name","description"],screening_answers:["question","answer"]};
const basic=["name","email","phone","location","github","portfolio","summary","experience_years","work_authorization","current_salary","expected_salary","salary_currency","notice_period","work_mode","employment_type","career_goals"];
const lists=["skills","soft_skills","languages","frameworks","tools","preferred_roles","preferred_companies","preferred_locations"];
function Entries({name,fields,rows,update}:{name:string,fields:string[],rows:Values[],update:(rows:Values[])=>void}){
  return <details className="disclosure"><summary>{pretty(name)} <small>{rows.length}</small></summary>{rows.map((row,i)=><fieldset key={i} className="entry"><legend>{pretty(name)} {i+1}</legend><div className="form-grid">{fields.map(f=><Field key={f} label={pretty(f)}>{f==="description"||f==="answer"?<textarea value={String(row[f]??"")} onChange={e=>update(rows.map((x,j)=>j===i?{...x,[f]:e.target.value}:x))}/>:<input value={String(row[f]??"")} onChange={e=>update(rows.map((x,j)=>j===i?{...x,[f]:e.target.value}:x))}/>}</Field>)}</div><Button type="button" variant="ghost" onClick={()=>update(rows.filter((_,j)=>j!==i))}><Trash2 size={15}/>Remove entry</Button></fieldset>)}<Button type="button" variant="outline" onClick={()=>update([...rows,{}])}><Plus size={15}/>Add entry</Button></details>;
}
function Editor({profile,reload}:{profile:Profile,reload:()=>void}){
  const [data,setData]=useState<Values>(profile.data??{}),[draft,setDraft]=useState(""),[file,setFile]=useState<File|null>(null);
  const action=useAction(),upload=useAction();const update=(key:string,v:unknown)=>setData(old=>({...old,[key]:v}));
  return <><section className="panel"><h2>Import a resume</h2><p className="muted">Extract PDF or DOCX text and review the details before approving your profile.</p><div className="toolbar"><input aria-label="Resume file" type="file" accept=".pdf,.docx" onChange={e=>setFile(e.target.files?.[0]??null)}/><Button variant="outline" disabled={!file||upload.busy} onClick={()=>void upload.run(async()=>{const f=new FormData();f.set("file",file!);const r=await api<{text:string}>("/profile/import","POST",f);setDraft(r.text);})}><Upload size={15}/>Extract text</Button></div>{upload.feedback}{draft&&<Field label="Extracted resume text for your review"><textarea rows={8} readOnly value={draft}/></Field>}</section>
    <form className="panel" onSubmit={e=>{e.preventDefault();void action.run(async()=>{await api("/profile","PUT",{data,base_version:profile.version});reload();});}}><div className="panel-title"><h2>Professional profile</h2><span className="pill">{profile.version?"Approved version "+profile.version:"New profile"}</span></div>
    <div className="form-grid">{basic.slice(0,6).map(f=><Field key={f} label={pretty(f)}><input type={f==="email"?"email":"text"} required={f==="name"} value={String(data[f]??"")} onChange={e=>update(f,e.target.value)}/></Field>)}</div><Field label="Professional summary"><textarea rows={3} value={String(data.summary??"")} onChange={e=>update("summary",e.target.value)}/></Field>
    <SkillFields data={data} update={update}/>
    {Object.entries(groups).map(([name,fields])=><Entries key={name} name={name} fields={fields} rows={Array.isArray(data[name])?(data[name] as unknown[]).map(v=>typeof v==="object"&&v!==null?v as Values:{[fields[0]]:String(v)}):[]} update={v=>update(name,v)}/>)}
    <details className="disclosure"><summary>Career preferences</summary><div className="form-grid">{basic.slice(7).map(f=><Field key={f} label={pretty(f)}><input value={String(data[f]??"")} onChange={e=>update(f,e.target.value)}/></Field>)}</div></details>
    {action.feedback}<Button disabled={action.busy}>{action.busy?"Saving…":"Approve and save profile"}</Button></form></>;
}
function SkillFields({data,update}:{data:Values,update:(key:string,value:unknown)=>void}){
  return <div className="form-grid">{lists.map(key=><Field key={key} label={pretty(key)+" (comma-separated)"}><input defaultValue={Array.isArray(data[key])?(data[key] as string[]).join(", "):String(data[key]??"")} onChange={e=>update(key,e.target.value.split(",").map(s=>s.trim()).filter(Boolean))}/></Field>)}</div>;
}
export function ProfileView(){
  const profile=useData<Profile>("/profile"),versions=useData<{version:number;created_at:string}[]>("/profile/versions"),action=useAction(),[confirmation,setConfirmation]=useState("");
  function reload(){profile.reload();versions.reload();}
  return <><Head title="My profile" subtitle="The approved evidence behind your matches, resumes, and practice questions."><Button variant="outline" asChild><a href="/api/profile/export" download="jobpilot-profile.json"><Download size={15}/>Export data</a></Button></Head><Load resource={profile}>{p=><Editor profile={p} reload={reload}/>}</Load>
    <section className="panel"><h2>Version history</h2><Load resource={versions}>{items=>items.length?<ul className="rows">{items.map(i=><li key={i.version}>Version {i.version}<span>{date(i.created_at)}</span></li>)}</ul>:<p className="muted">Approve your profile to create the first version.</p>}</Load></section>
    <details className="panel"><summary>Delete career data</summary><p>This permanently removes your stored career data, including jobs and applications. Type DELETE to confirm.</p><Field label="Confirmation"><input value={confirmation} onChange={e=>setConfirmation(e.target.value)}/></Field><Button variant="destructive" disabled={confirmation!=="DELETE"||action.busy} onClick={()=>void action.run(async()=>{await api("/profile","DELETE",{confirm:confirmation});setConfirmation("");reload();},"Career data deleted.")}>Delete career data</Button>{action.feedback}</details></>;
}
export function Memory(){
  const [q,setQ]=useState(""),[term,setTerm]=useState(""),res=useData<Values>("/memory?q="+encodeURIComponent(term)),action=useAction();
  return <><Head title="AI memory" subtitle="Search the evidence in your approved professional profile."><Button variant="outline" disabled={action.busy} onClick={()=>void action.run(async()=>{await api("/memory/index","POST");res.reload();},"Profile indexed.")}>Index profile</Button></Head>{action.feedback}<section className="panel"><form className="toolbar" onSubmit={e=>{e.preventDefault();setTerm(q);}}><input aria-label="Search profile memory" placeholder="Search a skill, project, or experience" value={q} onChange={e=>setQ(e.target.value)}/><Button><Search size={16}/>Search memory</Button></form><Load resource={res}>{d=>{const rows=(d.items??d.results??[]) as Values[];return <>{d.status&&<p className="muted">{String(d.status)}</p>}{rows.length?<Facts value={rows}/>:<Empty title="No matching evidence" href="/profile" action="Review your profile">Try another search or add approved profile details.</Empty>}</>;}}</Load></section></>;
}
