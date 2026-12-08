"use client";
import Link from "next/link";
import {useEffect,useState} from "react";
import {ChevronRight, ExternalLink} from "lucide-react";
import {api} from "@/lib/api";
import {allowedStatusChoices,date,pretty,safeUrl,type Application,type Question,type Values} from "@/lib/domain";
import {Button} from "./ui/button";
import {Empty,Facts,Field,Head,Load,Pager,useAction,useData} from "./shared";

const descriptions:Record<string,[string,string]>={queue:["Application queue","Review prepared materials and complete the next action."],applications:["Applied jobs","Roles with a recorded submission and their latest outcomes."],interviews:["Interview preparation","Practice predicted questions for a role using your submitted materials."],mock:["Mock interview","Choose an application and practice one question at a time."]};

export function Applications({mode}:{mode:string}){
  const res=useData<Application[]>("/applications"),[q,setQ]=useState(""),[filter,setFilter]=useState(""),[page,setPage]=useState(0);
  return <><Head title={descriptions[mode][0]} subtitle={descriptions[mode][1]}/><section className="panel"><Load resource={res}>{items=>{
    const base=items.filter(a=>mode==="queue"?!a.applied_at:mode==="applications"?Boolean(a.applied_at):true);
    const rows=base.filter(a=>(!filter||a.status===filter)&&[a.job.title,a.job.company].join(" ").toLowerCase().includes(q.toLowerCase()));
    return <><div className="toolbar"><input aria-label="Find application" placeholder="Find a role or company" value={q} onChange={e=>{setQ(e.target.value);setPage(0);}}/><select aria-label="Filter by status" value={filter} onChange={e=>{setFilter(e.target.value);setPage(0);}}><option value="">All statuses</option>{Array.from(new Set(base.map(a=>a.status))).map(s=><option value={s} key={s}>{pretty(s)}</option>)}</select></div>{rows.length?<><div className="list">{rows.slice(page*10,page*10+10).map(a=><Link className="list-row" key={a.id} href={"/applications/"+a.id+(mode==="mock"?"/mock":mode==="interviews"?"/hr":"")}><span className="monogram">{a.job.company.slice(0,1)}</span><span><b>{a.job.title}</b><small>{a.job.company}</small></span><span className="pill">{pretty(a.status)}</span><ChevronRight size={16}/></Link>)}</div><Pager count={rows.length} page={page} setPage={setPage}/></>:<Empty title={filter||q?"No matching applications":"No applications here yet"} href="/jobs" action="Open job discovery">Prepare a resume for a job to start tracking its application.</Empty>}</>;}}</Load></section></>;
}

const tabs={overview:"Overview",job:"Job description",match:"Match analysis",resume:"Submitted resume",letter:"Cover letter",hr:"HR interview",technical:"Technical interview",coding:"Coding questions",project:"Project questions",managerial:"Managerial interview",system_design:"System design",mock:"Mock interview",gaps:"Skill gaps",timeline:"Timeline",notes:"Notes"};

export function ApplicationDetail({id,tab}:{id:string,tab:string}){
  const resource=useData<Application>("/applications/"+id);
  return <Load resource={resource}>{a=>{
    const tabLabels:Record<string,string>={...tabs,resume:a.applied_at?"Submitted resume":"Attached resume"};
    return <><Head title={a.job.title} subtitle={a.job.company}><span className="pill">{pretty(a.status)}</span></Head>
    <nav className="tabs" aria-label="Application details">{Object.entries(tabLabels).map(([t,n])=><Link aria-current={t===tab?"page":undefined} key={t} href={"/applications/"+a.id+"/"+t}>{n}</Link>)}</nav><section className="panel"><h2>{tabLabels[tab]??"Application details"}</h2>
    {tab==="overview"?<Workflow a={a} reload={resource.reload}/>:tab==="job"?<p className="pre">{a.job.description}</p>:tab==="match"?(a.job.match?<Facts value={a.job.match}/>:<Empty title="No match analysis yet" href={"/jobs/"+a.job.id} action="Open job">Run match calculation on the job page to view score and skill breakdown.</Empty>):tab==="resume"?(a.resume?.text?<><p className="pre resume-paper">{a.resume.text}</p>{a.resume.id&&<Link className="text-link" href={"/resumes/"+a.resume.id}>Open resume studio<ChevronRight size={15}/></Link>}</>:<Empty title="No attached resume" href={"/jobs/"+a.job.id} action="Open job">Generate and approve a tailored resume for this role.</Empty>):tab==="letter"?(typeof a.cover_letter==="string"&&a.cover_letter?<p className="pre resume-paper">{a.cover_letter}</p>:<Facts value={a.cover_letter}/>):tab==="timeline"?(a.events?.length?<ol className="timeline">{a.events.map((v,i)=><li key={i}><b>{pretty(String(v.status))}</b><small>{date(String(v.created_at))}</small><p>{String(v.message??"")}</p></li>)}</ol>:<Empty title="No activity recorded yet">Status updates and submission confirmations will appear here.</Empty>):tab==="notes"?<Notes a={a} reload={resource.reload}/>:tab==="gaps"?<Facts value={a.job.match?.missing_skills??[]}/>:["hr","technical","coding","project","managerial","system_design","mock"].includes(tab)?<Interview key={a.id} a={a} tab={tab} reload={resource.reload}/>:<p>Select an application tab.</p>}</section></>;
  }}</Load>;
}

function Workflow({a,reload}:{a:Application,reload:()=>void}){
  const action=useAction(),posting=safeUrl(a.job.url);
  const terminal=["accepted","rejected","withdrawn"].includes(a.status);
  const choices=allowedStatusChoices(a.status);
  const defaultNext=a.applied_at?"":(choices[0]??"");
  const [next,setNext]=useState(defaultNext);
  useEffect(()=>{setNext(defaultNext);},[a.id,defaultNext]);

  return <><dl className="facts"><div><dt>Company</dt><dd>{a.job.company}</dd></div><div><dt>Prepared</dt><dd>{date(a.created_at)}</dd></div><div><dt>Applied</dt><dd>{a.applied_at?date(a.applied_at):<span className="muted">—</span>}</dd></div><div><dt>Match</dt><dd>{a.job.match?a.job.match.score+"%":"Unscored"}</dd></div><div><dt>Confirmation source</dt><dd>{pretty(a.confirmation_source||"legacy_unverified")}</dd></div><div><dt>Confirmation evidence</dt><dd>{a.evidence?<span className="pre">{a.evidence}</span>:<span className="muted">—</span>}</dd></div><div><dt>Recruiter</dt><dd>{a.recruiter?<span>{a.recruiter}</span>:<span className="muted">—</span>}</dd></div><div><dt>Screening answers</dt><dd><Facts value={a.screening_answers}/></dd></div></dl>
  {a.status==="pending_approval"&&<p className="muted">Review the attached resume and screening answers before approving. {a.screening_review_required?"Some screening answers require manual review.":""}</p>}{a.status==="pending_approval"&&<Button disabled={action.busy} onClick={()=>void action.run(async()=>{await api("/applications/"+a.id+"/approve","POST");reload();},"Application approved.")}>Approve application</Button>}
  {posting&&<div className="action-row"><a href={posting} target="_blank" rel="noreferrer" className="text-link">Open job posting<ExternalLink size={15}/></a></div>}
  {terminal?<p className="muted">This application is closed ({pretty(a.status)}).</p>:choices.length>0&&<details className="disclosure"><summary>Record an application update</summary><form key={`${a.id}-${a.status}-${a.evidence??""}-${a.recruiter??""}`} onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void action.run(async()=>{await api("/applications/"+a.id,"PATCH",{status:next||undefined,evidence:String(f.get("evidence")??""),recruiter:String(f.get("recruiter")??"")});reload();},"Application updated.");}}><Field label="New status"><select value={next} onChange={e=>setNext(e.target.value)}><option value="">Keep current status</option>{choices.map(s=><option key={s} value={s}>{pretty(s)}</option>)}</select></Field><Field label="Submission confirmation or reference"><textarea name="evidence" defaultValue={a.evidence??""} required={next==="applied"}/></Field><Field label="Recruiter details"><input name="recruiter" defaultValue={a.recruiter??""}/></Field><Button disabled={action.busy}>Save update</Button></form></details>}{action.feedback}</>;
}

function Notes({a,reload}:{a:Application,reload:()=>void}){
  const action=useAction(),[notes,setNotes]=useState(a.notes||"");
  useEffect(()=>{setNotes(a.notes||"");},[a.id,a.notes]);
  return <form onSubmit={e=>{e.preventDefault();void action.run(async()=>{await api("/applications/"+a.id,"PATCH",{notes});reload();},"Notes saved.");}}><Field label="Application notes"><textarea rows={8} value={notes} onChange={e=>setNotes(e.target.value)}/></Field>{action.feedback}<Button disabled={action.busy||(a.notes||"")===notes}>Save notes</Button></form>;
}

function Interview({a,tab,reload}:{a:Application,tab:string,reload:()=>void}){
  const savedLang=a.interview?.language;
  const resolvedLang=savedLang?.toLowerCase().startsWith("tanglish")?"tanglish":savedLang==="Tamil"||savedLang==="ta"?"ta":"en";
  const action=useAction(),[lang,setLang]=useState(savedLang?resolvedLang:"en"),[index,setIndex]=useState(0),[answer,setAnswer]=useState(""),[feedback,setFeedback]=useState<Values|null>(null);
  const all=a.interview?.questions??[],list=all.filter(q=>q.category===tab);
  const history=a.interview_sessions??[];
  const [questionCount,setQuestionCount]=useState(5);
  useEffect(()=>{if(all.length===5||all.length===10||all.length===15)setQuestionCount(all.length);},[a.id,all.length]);
  const safeIndex=all.length?Math.min(index,all.length-1):0;
  useEffect(()=>{if(savedLang)setLang(resolvedLang);},[a.id,savedLang,resolvedLang]);
  useEffect(()=>{setIndex(prev=>all.length?Math.min(prev,all.length-1):0);},[all.length]);
  const startOver=(n:number)=>{setIndex(n);setAnswer("");setFeedback(null);};
  return <><div className="toolbar"><select aria-label="Practice language" value={lang} onChange={e=>setLang(e.target.value)}><option value="en">English</option><option value="ta">தமிழ்</option><option value="tanglish">Tanglish</option></select><select aria-label="Question count" value={questionCount} onChange={e=>setQuestionCount(Number(e.target.value))}>{[5,10,15].map(n=><option key={n} value={n}>{n} questions</option>)}</select><Button type="button" variant="outline" disabled={action.busy} onClick={()=>void action.run(async()=>{await api("/applications/"+a.id+"/interview","POST",{language:lang,question_count:questionCount});setIndex(0);setAnswer("");setFeedback(null);reload();},"Practice questions updated.")}>{all.length?"Regenerate questions":"Generate practice questions"}</Button></div>{action.feedback}<p className="muted">{a.interview?.label||"These predicted practice questions are generated for this role."}</p>
  {history.length>0&&<div className="toolbar"><Field label="Saved interview session"><select value={a.interview?.pack_id??""} disabled={action.busy} onChange={e=>{const pack=e.target.value;if(pack)void action.run(async()=>{await api("/applications/"+a.id+"/interview/sessions/"+encodeURIComponent(pack)+"/activate","POST");startOver(0);reload();},"Interview session restored.");}}><option value="">Current legacy session</option>{history.map(h=><option key={h.pack_id} value={h.pack_id}>{date(h.created_at)} · {h.count} questions · {h.language??"English"}</option>)}</select></Field></div>}
  {tab==="system_design"&&!list.length&&<p className="muted">Choose a 10- or 15-question set to include system design.</p>}
  {Boolean(a.interview?.study_plan?.length)&&<details className="disclosure"><summary>Study plan</summary><ul className="fact-list">{a.interview?.study_plan?.map((step,i)=><li key={i}>{step}</li>)}</ul></details>}
  {tab==="mock"&&all.length?<article className="question"><small>Question {safeIndex+1} of {all.length} · {pretty(all[safeIndex].category)}</small><h3>{all[safeIndex].question}</h3><form onSubmit={e=>{e.preventDefault();void action.run(async()=>{const result=await api<Values>("/applications/"+a.id+"/practice","POST",{question_index:safeIndex,answer,language:lang,pack_id:a.interview?.pack_id});setFeedback(result);reload();});}}><Field label="Your practice answer"><textarea required maxLength={8000} rows={6} value={answer} onChange={e=>setAnswer(e.target.value)}/></Field><div className="toolbar"><Button disabled={action.busy||!answer.trim()}>Evaluate answer</Button><Button type="button" variant="outline" onClick={()=>startOver((safeIndex+1)%all.length)}>Next question</Button></div></form>{feedback&&<div className="feedback"><h3>Practice feedback</h3><Facts value={feedback}/></div>}</article>:list.length?list.map((question:Question,i)=><details key={i} className="disclosure"><summary>{question.question}</summary><Facts value={Object.fromEntries(Object.entries(question).filter(([k])=>!["question","category"].includes(k)))}/></details>):<Empty title="No practice questions yet">Generate a practice set using the configured Ollama model.</Empty>}
  {tab==="mock"&&Boolean(a.attempts?.length)&&<details className="disclosure"><summary>Past practice attempts</summary><Facts value={a.attempts}/></details>}</>;
}
