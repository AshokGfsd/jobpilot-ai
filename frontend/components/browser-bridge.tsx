"use client";
import {useState} from "react";
import Link from "next/link";
import {api} from "@/lib/api";
import {Button} from "./ui/button";
import {Field,useAction,useData} from "./shared";

type Status={configured:boolean;available:boolean;connected:boolean};
type Draft={url:string;description:string};

export function BrowserBridge(){
  const status=useData<Status>("/browser-bridge"),act=useAction(),saveAct=useAction(),matchAct=useAction();
  const [url,setUrl]=useState(""),[draft,setDraft]=useState<Draft|null>(null),[selected,setSelected]=useState(false);
  const [title,setTitle]=useState(""),[company,setCompany]=useState(""),[location,setLocation]=useState("");
  const [reviewed,setReviewed]=useState(false),[complete,setComplete]=useState(false),[saved,setSaved]=useState<number|null>(null);
  const reset=()=>{setDraft(null);setSelected(false);setReviewed(false);setComplete(false);setSaved(null);setTitle("");setCompany("");setLocation("");};
  const connect=(action:"connect"|"disconnect")=>void act.run(async()=>{
    if(action==="disconnect")reset();
    try{await api("/browser-bridge/"+action,"POST");}finally{status.reload();}
  },action==="connect"?"Browser connection verified.":"Browser disconnected.");
  const capture=()=>void act.run(async()=>{
    setDraft(null);setReviewed(false);setComplete(false);setSaved(null);
    setTitle("");setCompany("");setLocation("");
    try{setDraft(await api<Draft>("/browser-bridge/capture","POST",{url,confirm:true}));}
    finally{status.reload();}
  },"Selection captured. Review before importing.");
  return <section className="panel">
    <div className="panel-title"><h2>Connect Browser</h2><span className="pill">{status.data?.connected?"Connected":status.data?.available?"Bridge ready":status.data?.configured?"Bridge offline":"Not configured"}</span></div>
    <p className="muted">Private Chrome DevTools MCP bridge on your desktop. Import only a job description you personally select on an individual LinkedIn posting. No background searches, account passwords, cookies or browser navigation.</p>
    {status.error&&<p role="alert" className="feedback error">{status.error}</p>}
    {!status.data?.available&&<p>On the Chromium desktop host, run <code>bash scripts/setup-browser.sh</code>. Keep that terminal open.</p>}
    <div className="toolbar">
      <Button variant="outline" disabled={act.busy} onClick={status.reload}>Refresh status</Button>
      <Button disabled={act.busy||!status.data?.available} onClick={()=>connect("connect")}>{status.data?.connected?"Check connection":"Connect Browser"}</Button>
      <Button variant="outline" disabled={act.busy||!status.data?.connected} onClick={()=>connect("disconnect")}>Disconnect</Button>
    </div>
    {act.feedback}
    {status.data?.connected&&<div className="disclosure">
      <p>Open the individual posting in Chromium, expand its description, highlight the full description, then paste its direct job URL below. Leave the text selected. Use only content you are permitted to copy.</p>
      <Field label="Direct LinkedIn job URL"><input type="url" maxLength={2048} value={url} onChange={e=>{setUrl(e.target.value);reset();}} placeholder="https://www.linkedin.com/jobs/view/123456789/"/></Field>
      <label className="check"><input type="checkbox" checked={selected} onChange={e=>setSelected(e.target.checked)}/>I selected the job description and authorize this one capture.</label>
      <Button disabled={!selected||!url.trim()||act.busy||saveAct.busy} onClick={capture}>Capture selected description</Button>
    </div>}
    {draft&&!saved&&<form className="disclosure" onSubmit={e=>{
      e.preventDefault();if(!reviewed)return;
      void saveAct.run(async()=>{
        const job=await api<{id:number}>("/jobs","POST",{title:title.trim(),company:company.trim(),location:location.trim(),url:draft.url,description:draft.description.trim(),details:{portal_source:"LinkedIn",discovery_method:"browser_selection",description_is_excerpt:!complete}});
        setSaved(job.id);
      },"Job saved or existing duplicate found. Open the saved job to verify its details.");
    }}>
      <h3>Review job before import</h3>
      <p className="muted">{draft.url}</p>
      <div className="form-grid">
        <Field label="Job title"><input required maxLength={300} value={title} onChange={e=>{setTitle(e.target.value);setReviewed(false);}}/></Field>
        <Field label="Company"><input required maxLength={300} value={company} onChange={e=>{setCompany(e.target.value);setReviewed(false);}}/></Field>
        <Field label="Location"><input maxLength={300} value={location} onChange={e=>{setLocation(e.target.value);setReviewed(false);}}/></Field>
      </div>
      <Field label="Selected job description"><textarea required minLength={80} maxLength={30000} rows={12} value={draft.description} onChange={e=>{setDraft({...draft,description:e.target.value});setReviewed(false);setComplete(false);}}/></Field>
      <label className="check"><input type="checkbox" checked={complete} onChange={e=>{setComplete(e.target.checked);setReviewed(false);}}/>I verified this is the complete description (otherwise marked as an excerpt).</label>
      <label className="check"><input type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>I reviewed the posting and approve saving it.</label>
      <div className="toolbar"><Button disabled={!reviewed||!title.trim()||!company.trim()||draft.description.trim().length<80||saveAct.busy||act.busy}>Save job</Button><Button type="button" variant="outline" disabled={saveAct.busy} onClick={reset}>Discard preview</Button></div>
    </form>}
    {saveAct.feedback}
    {saved!==null&&<div className="toolbar">
      <Button asChild><Link href={"/jobs/"+saved}>Open saved job</Link></Button>
      <Button variant="outline" disabled={matchAct.busy} onClick={()=>void matchAct.run(async()=>{await api("/jobs/"+saved+"/match","POST");},"Match calculated. Open the saved job for results and resume preparation.")}>Calculate match</Button>
      <Button variant="outline" onClick={reset}>Import another job</Button>
    </div>}
    {matchAct.feedback}
  </section>;
}
