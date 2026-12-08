"use client";
import {useEffect,useRef,useState} from "react";
import {Download, Plus, Search, Trash2, Upload} from "lucide-react";
import {api} from "@/lib/api";
import {mergeImportedProfile,pruneSkillCategories} from "@/lib/profile-import";
import {date,pretty,type Profile,type Values} from "@/lib/domain";
import {Empty,Facts,Field,Head,Load,useAction,useData} from "./shared";
import {Button} from "./ui/button";

const groups:Record<string,string[]>={projects:["name","description","technologies","github","url"],experience:["title","company","start_date","end_date","description"],internships:["title","company","start_date","end_date","description"],education:["degree","field","institution","start_date","end_date","gpa","description"],certifications:["name","issuer","date","start_date","end_date","description"],achievements:["name","description"],screening_answers:["question","answer","approved"]};
const basic=["name","email","phone","location","github","linkedin","portfolio","summary","experience_years","work_authorization","current_salary","expected_salary","salary_currency","notice_period","work_mode","employment_type","career_goals"];
const lists=["skills","soft_skills","languages","frameworks","tools","preferred_roles","preferred_companies","preferred_locations"];
const preferenceKeys=["preferred_roles","preferred_locations","work_mode","expected_salary","salary_currency","current_salary","notice_period","employment_type","career_goals"] as const;

function normalizeProfileData(raw:Values):Values{
  const next:Values={...raw};
  const prefs=raw.preferences;
  if(prefs&&typeof prefs==="object"&&!Array.isArray(prefs)){
    for(const key of preferenceKeys){
      const prefVal=(prefs as Values)[key];
      const topVal=next[key];
      const missingTop=topVal===undefined||topVal===null||topVal===""||(Array.isArray(topVal)&&topVal.length===0);
      if(missingTop&&prefVal!==undefined&&prefVal!==null){
        next[key]=prefVal;
      }
    }
  }
  return next;
}

function prepareProfileForSave(raw:Values):Values{
  const next:Values={...raw};
  if(next.preferences&&typeof next.preferences==="object"&&!Array.isArray(next.preferences)){
    const remaining:Values={...(next.preferences as Values)};
    for(const key of preferenceKeys)delete remaining[key];
    if(Object.keys(remaining).length===0)delete next.preferences;
    else next.preferences=remaining;
  }
  return pruneSkillCategories(next);
}

function toCsv(value:unknown):string{
  return Array.isArray(value)?value.map(String).join(", "):typeof value==="string"?value:"";
}
function parseCsv(raw:string):string[]{
  return raw.split(",").map(s=>s.trim()).filter(Boolean);
}

function Entries({name,fields,rows,update}:{name:string,fields:string[],rows:Values[],update:(rows:Values[])=>void}){
  const textFields=fields.filter(f=>f!=="approved");
  const hasApproved=fields.includes("approved");
  return <details className="disclosure"><summary>{pretty(name)} <small>{rows.length}</small></summary>{rows.map((row,i)=><fieldset key={i} className="entry"><legend>{pretty(name)} {i+1}</legend><div className="form-grid">{textFields.map(f=>f==="technologies"?<CommaListInput key={f} label="Technologies (comma-separated)" value={row[f]} onChange={items=>update(rows.map((x,j)=>j===i?{...x,[f]:items}:x))}/>:<Field key={f} label={pretty(f)}>{f==="description"||f==="answer"?<textarea value={String(row[f]??"")} onChange={e=>update(rows.map((x,j)=>j===i?{...x,[f]:e.target.value}:x))}/>:<input value={String(row[f]??"")} onChange={e=>update(rows.map((x,j)=>j===i?{...x,[f]:e.target.value}:x))}/>}</Field>)}</div>{hasApproved&&<label className="check"><input type="checkbox" checked={Boolean(row.approved)} onChange={e=>update(rows.map((x,j)=>j===i?{...x,approved:e.target.checked}:x))}/>Approved for applications</label>}<Button type="button" variant="ghost" onClick={()=>update(rows.filter((_,j)=>j!==i))}><Trash2 size={15}/>Remove entry</Button></fieldset>)}<Button type="button" variant="outline" onClick={()=>update([...rows,hasApproved?{approved:false}:{}])}><Plus size={15}/>Add entry</Button></details>;
}

function Editor({profile,reload}:{profile:Profile,reload:()=>void}){
  const [data,setData]=useState<Values>(()=>normalizeProfileData(profile.data??{})),[draft,setDraft]=useState(""),[file,setFile]=useState<File|null>(null);
  const [suggested,setSuggested]=useState<Values|null>(null),[requiresApproval,setRequiresApproval]=useState(false),[appliedNotice,setAppliedNotice]=useState(""),[warnings,setWarnings]=useState<string[]>([]);
  const action=useAction(),upload=useAction();
  useEffect(()=>{setData(normalizeProfileData(profile.data??{}));},[profile.version,profile.data]);
  const update=(key:string,v:unknown)=>setData(old=>({...old,[key]:v}));

  function applySuggested(){
    if(!suggested)return;
    const normalized=normalizeProfileData(suggested);
    setData(old=>mergeImportedProfile(old,normalized));
    setAppliedNotice("Extracted details merged into your local draft. Existing nonempty fields were kept; compare the preview and update any conflicts before approval.");
  }

  return <><section className="panel"><h2>Import a resume</h2><p className="muted">Extract PDF or DOCX text and review the details before approving your profile.</p><div className="toolbar"><input aria-label="Resume file" type="file" accept=".pdf,.docx" onChange={e=>{setFile(e.target.files?.[0]??null);setDraft("");setSuggested(null);setWarnings([]);setAppliedNotice("");}}/><Button type="button" variant="outline" disabled={!file||upload.busy} onClick={()=>void upload.run(async()=>{const f=new FormData();f.set("file",file!);setDraft("");setSuggested(null);setWarnings([]);setAppliedNotice("");const r=await api<{text:string;suggested_profile?:Values;profile?:Values;requires_approval?:boolean;extraction_warnings?:string[]}>("/profile/import","POST",f);setDraft(r.text);setSuggested(r.suggested_profile??r.profile??null);setRequiresApproval(Boolean(r.requires_approval));setWarnings(r.extraction_warnings??[]);setAppliedNotice("");})}><Upload size={15}/>{upload.busy?"Extracting profile…":"Extract profile"}</Button></div>{upload.feedback}{draft&&<Field label="Extracted resume text for your review"><textarea rows={8} readOnly value={draft}/></Field>}{suggested&&Object.keys(suggested).length>0&&<div className="disclosure"><h3>Extracted profile suggestions</h3>{requiresApproval&&<p className="muted">These extracted details require your review and are not saved until you approve your profile.</p>}{warnings.length>0&&<div role="status" className="feedback"><b>Review required</b><ul>{warnings.map(w=><li key={w}>{w}</li>)}</ul></div>}<Facts value={suggested}/><div className="toolbar"><Button type="button" variant="outline" onClick={applySuggested}>Apply extracted details to draft</Button></div>{appliedNotice&&<div role="status" className="feedback">{appliedNotice}</div>}</div>}</section>
    <form className="panel" onSubmit={e=>{e.preventDefault();void action.run(async()=>{await api("/profile","PUT",{data:prepareProfileForSave(data),base_version:profile.version});reload();},"Profile saved and approved.");}}><div className="panel-title"><h2>Professional profile</h2><span className="pill">{profile.version?"Approved version "+profile.version:"New profile"}</span></div>
    <div className="form-grid">{basic.slice(0,7).map(f=><Field key={f} label={pretty(f)}><input type={f==="email"?"email":"text"} required={f==="name"} value={String(data[f]??"")} onChange={e=>update(f,e.target.value)}/></Field>)}</div><Field label="Professional summary"><textarea rows={3} value={String(data.summary??"")} onChange={e=>update("summary",e.target.value)}/></Field>
    <SkillFields data={data} update={update}/>{data.skill_categories&&typeof data.skill_categories==="object"&&!Array.isArray(data.skill_categories)?<details className="disclosure"><summary>Imported skill categories</summary><p className="muted">Reference grouping from the resume. Edit the main Skills field to change the approved matching skills.</p><Facts value={pruneSkillCategories(data).skill_categories}/></details>:null}
    {Object.entries(groups).map(([name,fields])=><Entries key={name} name={name} fields={fields} rows={Array.isArray(data[name])?(data[name] as unknown[]).map(v=>typeof v==="object"&&v!==null?v as Values:{[fields[0]]:String(v)}):[]} update={v=>update(name,v)}/>)}
    <details className="disclosure"><summary>Career preferences</summary><div className="form-grid">{basic.slice(8).map(f=><Field key={f} label={pretty(f)}><input value={String(data[f]??"")} onChange={e=>update(f,e.target.value)}/></Field>)}<CommaListInput label="Resume section order (comma-separated)" value={data.resume_section_order} onChange={items=>update("resume_section_order",items)}/></div></details>
    {action.feedback}<Button disabled={action.busy}>{action.busy?"Saving…":"Approve and save profile"}</Button></form></>;
}

function CommaListInput({label,value,onChange}:{label:string,value:unknown,onChange:(items:string[])=>void}){
  const initial=toCsv(value);
  const [text,setText]=useState(initial);
  const lastEmitted=useRef(JSON.stringify(parseCsv(initial)));
  useEffect(()=>{
    const incoming=Array.isArray(value)?value.map(String):parseCsv(toCsv(value));
    const serialized=JSON.stringify(incoming);
    if(serialized!==lastEmitted.current){
      lastEmitted.current=serialized;
      setText(incoming.join(", "));
    }
  },[value]);
  return <Field label={label}><input value={text} onChange={e=>{const next=e.target.value;setText(next);const parsed=parseCsv(next);lastEmitted.current=JSON.stringify(parsed);onChange(parsed);}}/></Field>;
}

function SkillFields({data,update}:{data:Values,update:(key:string,value:unknown)=>void}){
  return <div className="form-grid">{lists.map(key=><CommaListInput key={key} label={pretty(key)+" (comma-separated)"} value={data[key]} onChange={items=>update(key,items)}/>)}</div>;
}

export function ProfileView(){
  const profile=useData<Profile>("/profile"),versions=useData<{version:number;created_at:string}[]>("/profile/versions"),action=useAction(),inspect=useAction(),[confirmation,setConfirmation]=useState("");
  const [inspected,setInspected]=useState<{version:number;data:Values;created_at:string}|null>(null);
  function reload(){profile.reload();versions.reload();}
  return <><Head title="My profile" subtitle="The approved evidence behind your matches, resumes, and practice questions."><Button variant="outline" asChild><a href="/api/profile/export" download="jobpilot-profile.json"><Download size={15}/>Export data</a></Button></Head><Load resource={profile}>{p=><Editor profile={p} reload={reload}/>}</Load>
    <section className="panel"><h2>Version history</h2><Load resource={versions}>{items=>items.length?<><ul className="rows">{items.map(i=><li key={i.version}><div><b>Version {i.version}</b><small>{date(i.created_at)}</small></div><Button type="button" variant="outline" disabled={inspect.busy} onClick={()=>void inspect.run(async()=>{setInspected(await api<{version:number;data:Values;created_at:string}>("/profile/versions/"+i.version));})}>{inspected?.version===i.version?"Reload":"Inspect"}</Button></li>)}</ul>{inspect.feedback}{inspected&&<div className="disclosure"><div className="panel-title"><div><h3>Version {inspected.version}</h3><p className="muted">Approved {date(inspected.created_at)}</p></div><Button type="button" variant="ghost" onClick={()=>setInspected(null)}>Close</Button></div><Facts value={inspected.data}/></div>}</>:<p className="muted">Approve your profile to create the first version.</p>}</Load></section>
    <details className="panel"><summary>Delete career data</summary><p>This permanently removes your stored career data, including jobs and applications. Type DELETE to confirm.</p><Field label="Confirmation"><input value={confirmation} onChange={e=>setConfirmation(e.target.value)}/></Field><Button variant="destructive" disabled={confirmation!=="DELETE"||action.busy} onClick={()=>void action.run(async()=>{await api("/profile","DELETE",{confirm:confirmation});setConfirmation("");setInspected(null);reload();},"Career data deleted.")}>Delete career data</Button>{action.feedback}</details></>;
}

export function Memory(){
  const [q,setQ]=useState(""),[term,setTerm]=useState(""),res=useData<Values>("/memory?q="+encodeURIComponent(term)),action=useAction();
  return <><Head title="AI memory" subtitle="Search the evidence in your approved professional profile."><Button variant="outline" disabled={action.busy} onClick={()=>void action.run(async()=>{await api("/memory/index","POST");res.reload();},"Profile indexed.")}>Index profile</Button></Head>{action.feedback}<section className="panel"><form className="toolbar" onSubmit={e=>{e.preventDefault();setTerm(q);}}><input aria-label="Search profile memory" placeholder="Search a skill, project, or experience" value={q} onChange={e=>setQ(e.target.value)}/><Button><Search size={16}/>Search memory</Button></form><Load resource={res}>{d=>{const rows=(d.items??d.results??[]) as Values[];if(d.status==="index_required")return <><div className="feedback" role="status">{d.profile_version?`Profile version ${String(d.profile_version)} has not been indexed with the current embedding model yet. Select "Index profile" above to build searchable memory.`:"Save and approve your profile first, then select \"Index profile\" to search your evidence."}</div>{!d.profile_version&&<Empty title="No approved profile yet" href="/profile" action="Open my profile">Save an approved profile before indexing memory.</Empty>}</>;return <>{d.status&&<p className="muted">Status: {pretty(String(d.status))}</p>}{rows.length?<Facts value={rows}/>:<Empty title="No matching evidence" href="/profile" action="Review your profile">Try another search or add approved profile details.</Empty>}</>;}}</Load></section></>;
}
