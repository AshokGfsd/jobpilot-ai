"use client";
import Link from "next/link";
import {ArrowRight,BriefcaseBusiness,ClipboardCheck,Compass,FileText,Plus,Route,Target} from "lucide-react";
import type {Application,Overview} from "@/lib/domain";
import {date,pretty} from "@/lib/domain";
import {Button} from "./ui/button";
import {useData,Load,Head,Empty} from "./shared";

export function Dashboard(){
  const stats=useData<Overview>("/overview"),apps=useData<Application[]>("/applications");
  return <><Head title="Career overview" subtitle="Your search, applications, and next steps in one place."><Button asChild><Link href="/jobs/import"><Plus size={17}/>Import a job</Link></Button></Head>
  <Load resource={stats}>{s=><><div className="metrics">{[
    [Compass,"Discovered jobs",s.discovered,"jobs"],[Target,"Strong matches",s.strong_matches,"recommended?min=80"],[ClipboardCheck,"Pending approvals",s.pending,"queue"],[BriefcaseBusiness,"Applications",s.total,"applications"]
  ].map(([IconType,label,value,path])=>{const Icon=IconType as typeof Compass;return <Link href={"/"+path} key={String(label)} className="metric"><span className="metric-icon"><Icon size={19}/></span><strong>{String(value)}</strong><span>{String(label)}</span></Link>;})}</div>
  <div className="overview-grid"><section className="panel"><div className="panel-title"><div><h2>Application outcomes</h2><p>Current totals across your tracked jobs</p></div><Route size={21}/></div><div className="chart">{[["Resumes generated",s.resumes],["Interviews scheduled",s.interviews],["Offers received",s.offers],["Rejections",s.rejections]].map(([name,value],i)=><div className="chart-row" key={name}><span>{name}</span><div className="track"><i className={"bar b"+i} style={{width:(100*Number(value)/Math.max(1,s.resumes,s.interviews,s.offers,s.rejections))+"%"}}/></div><b>{value}</b></div>)}</div><div className="panel-foot">Application-to-interview conversion<strong>{Number(s.conversion??0).toFixed(1)}%</strong></div></section>
  <section className="focus-panel"><div className="focus-top"><span className="focus-symbol"><FileText size={24}/></span><span>Next step</span></div><h2>{s.pending?"Review your queue":s.discovered?"Review discovered jobs":"Start with a job"}</h2><p>{s.pending?"Check the tailored materials for applications waiting for approval.":s.discovered?"Compare the job requirements against your approved profile.":"Save a job description to match it against your skills and prepare a tailored resume."}</p><Link href={s.pending?"/queue":s.discovered?"/jobs":"/jobs/import"}>{s.pending?"Open queue":s.discovered?"Explore jobs":"Import a job"}<ArrowRight size={16}/></Link></section></div></>}</Load>
  <section className="panel"><div className="panel-title"><h2>Recent applications</h2><Link className="text-link" href="/applications">View applications<ArrowRight size={15}/></Link></div><Load resource={apps}>{rows=>rows.length?<div className="list">{rows.slice(0,5).map(a=><Link className="list-row" href={"/applications/"+a.id} key={a.id}><span className="monogram">{a.job.company.slice(0,1)}</span><span><b>{a.job.title}</b><small>{a.job.company}</small></span><span className="pill">{pretty(a.status)}</span><small>{date(a.created_at)}</small></Link>)}</div>:<Empty title="Your application history starts here" href="/jobs" action="Open job discovery">Prepare an application from a job and its approved resume.</Empty>}</Load></section></>;
}
