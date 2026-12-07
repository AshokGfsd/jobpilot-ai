"use client";
import { useEffect,useState,useRef, type ReactNode } from "react";
import Link from "next/link";
import { ArrowUpRight, Compass, LoaderCircle, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { pretty } from "@/lib/domain";
import { Button } from "./ui/button";

export function useData<T>(path:string, revision=0) {
  const scope=path+"~"+revision;
  const [result,setResult]=useState<{scope:string,data:T|null,error:string}>({scope:"",data:null,error:""});
  const [retry,setRetry]=useState(0);
  useEffect(()=>{const controller=new AbortController();
    api<T>(path,"GET",undefined,controller.signal)
      .then(data=>{if(!controller.signal.aborted)setResult({scope,data,error:""});})
      .catch(e=>{if(!controller.signal.aborted)setResult({scope,data:null,error:e instanceof Error?e.message:"The request failed."});});
    return ()=>controller.abort();
  },[scope,path,retry]);
  const active=result.scope===scope?result:{data:null,error:""};
  return {
    data:active.data,
    error:active.error,
    reload:()=>{
      setResult(prev=>prev.scope===scope&&prev.error?{scope,data:prev.data,error:""}:prev);
      setRetry(x=>x+1);
    }
  };
}
export function useAction() {
  const [busy,setBusy]=useState(false), [message,setMessage]=useState(""), [error,setError]=useState("");
  const locked=useRef(false);
  async function run(fn:()=>Promise<void>,success="") {
    if(locked.current)return;
    locked.current=true;setBusy(true);setMessage("");setError("");
    try {await fn();setMessage(success);} catch(e){setError(e instanceof Error?e.message:"The request failed.");}
    finally {locked.current=false;setBusy(false);}
  }
  return {busy,run,feedback:error?<div role="alert" className="feedback error">{error}</div>:message?<div role="status" className="feedback">{message}</div>:null};
}
export function Load<T>({resource,children}:{resource:ReturnType<typeof useData<T>>,children:(value:T)=>ReactNode}) {
  if(resource.error)return <div className="error-box" role="alert"><p>{resource.error}</p><Button variant="outline" onClick={resource.reload}><RefreshCw size={15}/>Retry</Button></div>;
  if(resource.data===null)return <p className="loading" role="status"><LoaderCircle className="spin" size={18}/>Loading workspace data…</p>;
  return <>{children(resource.data)}</>;
}
export function Empty({title,children,href,action}:{title:string,children?:ReactNode,href?:string,action?:string}) {
  return <div className="empty"><span className="empty-icon"><Compass size={24}/></span><h3>{title}</h3>{children&&<p>{children}</p>}{href&&<Link className="text-link" href={href}>{action}<ArrowUpRight size={15}/></Link>}</div>;
}
export function Head({title,subtitle,children}:{title:string,subtitle?:string,children?:ReactNode}) {return <header className="page-head"><div><h1>{title}</h1>{subtitle&&<p>{subtitle}</p>}</div>{children}</header>;}
export function Field({label,children}:{label:string,children:ReactNode}) {return <label className="field"><span>{label}</span>{children}</label>;}
export function Facts({value}:{value:unknown}) {
  if(value===null || value===undefined || value==="")return <span className="muted">—</span>;
  if(Array.isArray(value))return value.length ? <ul className="fact-list">{value.map((item,i)=><li key={i}><Facts value={item}/></li>)}</ul> : <span className="muted">None recorded</span>;
  if(typeof value==="object")return <dl className="facts">{Object.entries(value).map(([k,v])=><div key={k}><dt>{pretty(k)}</dt><dd><Facts value={v}/></dd></div>)}</dl>;
  return <span className="pre">{typeof value==="boolean"?(value?"Yes":"No"):String(value)}</span>;
}
export function Pager({page,setPage,count,size=10}:{page:number,setPage:(page:number)=>void,count:number,size?:number}) {
  const pages=Math.max(1,Math.ceil(count/size)); if(pages===1)return null;
  return <div className="pager"><Button variant="outline" disabled={page===0} onClick={()=>setPage(page-1)}>Previous</Button><span>Page {page+1} of {pages}</span><Button variant="outline" disabled={page+1>=pages} onClick={()=>setPage(page+1)}>Next</Button></div>;
}
