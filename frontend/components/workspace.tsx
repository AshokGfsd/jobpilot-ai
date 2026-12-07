"use client";
import { useEffect,useRef,useState } from "react";
import { usePathname } from "next/navigation";
import Link from "next/link";
import {Activity, AudioLines, Bell, BookOpen, Boxes, BriefcaseBusiness, ChevronRight, CircleUserRound, ClipboardList, Compass, Crosshair, FileText, GraduationCap, House, Layers3, LogOut, Menu, Moon, Orbit, Plane, Settings2, SlidersHorizontal, Sun, X} from "lucide-react";
import {api,RequestError} from "@/lib/api";
import type {User} from "@/lib/domain";
import {Button} from "./ui/button";
import {Empty,Field,useAction} from "./shared";
import {Dashboard} from "./dashboard";
import {ProfileView,Memory} from "./profile";
import {Applications,ApplicationDetail,Jobs,JobDetail,Resumes,ResumeDetail} from "./career";
import {Automation,Providers,Settings,Records,SkillGaps} from "./operations";

const groups=[
  {title:"Workspace",links:[["","Overview",House],["profile","My profile",CircleUserRound],["memory","AI memory",Orbit]]},
  {title:"Job search",links:[["jobs","Job discovery",Compass],["recommended","Recommended jobs",Crosshair],["queue","Application queue",ClipboardList],["applications","Applied jobs",BriefcaseBusiness]]},
  {title:"Preparation",links:[["resumes","Resume studio",FileText],["interviews","Interview preparation",GraduationCap],["mock","Mock interview",AudioLines],["gaps","Skill gap analysis",BookOpen]]},
  {title:"Operations",links:[["providers","Job providers",Boxes],["automation","Automation center",SlidersHorizontal],["activity","Agent activity",Activity],["notifications","Notifications",Bell],["settings","Settings",Settings2]]}
] as const;
function Brand(){return <div className="brand"><span className="brand-mark"><Plane size={25} strokeWidth={2.2}/></span>JobPilot<span className="brand-ai">AI</span></div>;}
function Login({onLogin}:{onLogin:(u:User)=>void}) {
  const action=useAction();
  return <main className="login"><section className="login-info"><Brand/><div className="login-heading"><span className="route-icon"><Compass size={44}/></span><h1>Your career<br/>workspace.</h1><p>Manage your opportunities from discovery to interview.</p></div><div className="route-drawing" aria-hidden="true"><i/><i/><i/><i/><span><Plane/></span></div></section>
    <section className="login-form"><form onSubmit={e=>{e.preventDefault();const password=new FormData(e.currentTarget).get("password");void action.run(async()=>{await api("/auth/login","POST",{password});onLogin(await api<User>("/auth/me"));});}}>
    <h2>Sign in to JobPilot</h2><p className="muted">Enter your workspace password to continue.</p><Field label="Workspace password"><input name="password" type="password" autoComplete="current-password" required autoFocus/></Field>{action.feedback}<Button disabled={action.busy}>{action.busy?"Signing in…":"Sign in"}<ChevronRight size={17}/></Button></form></section></main>;
}
export default function Workspace(){
  const path=usePathname(),[view="",id,tab]=path.split("/").filter(Boolean);
  const [user,setUser]=useState<User|null|undefined>(undefined),[error,setError]=useState(""),[attempt,setAttempt]=useState(0);
  const [mobile,setMobile]=useState(false),[dark,setDark]=useState(false);
  const openBtnRef=useRef<HTMLButtonElement>(null),closeBtnRef=useRef<HTMLButtonElement>(null),restoreFocus=useRef(false);
  const signout=useAction();
  useEffect(()=>{const ctrl=new AbortController();setError("");
    api<User>("/auth/me","GET",undefined,ctrl.signal).then(setUser).catch(e=>{if(ctrl.signal.aborted)return;if(e instanceof RequestError&&e.status===401)setUser(null);else setError(e.message);});
    const expired=()=>setUser(null);window.addEventListener("jobpilot-session-ended",expired);
    return ()=>{ctrl.abort();window.removeEventListener("jobpilot-session-ended",expired);};
  },[attempt]);
  useEffect(()=>{const mode=localStorage.getItem("jobpilot-theme");setDark(mode?mode==="dark":matchMedia("(prefers-color-scheme: dark)").matches);},[]);
  useEffect(()=>{document.documentElement.dataset.theme=dark?"dark":"light";},[dark]);
  useEffect(()=>{restoreFocus.current=false;setMobile(false);},[path]);
  useEffect(()=>{if(!mobile)return;const close=(e:KeyboardEvent)=>{if(e.key==="Escape"){restoreFocus.current=true;setMobile(false);}};window.addEventListener("keydown",close);return ()=>window.removeEventListener("keydown",close);},[mobile]);
  useEffect(()=>{if(mobile){closeBtnRef.current?.focus();}else if(restoreFocus.current){restoreFocus.current=false;openBtnRef.current?.focus();}},[mobile]);
  if(error)return <main className="startup"><Brand/><div className="error-box" role="alert"><p>{error}</p></div><Button onClick={()=>setAttempt(a=>a+1)}>Retry connection</Button></main>;
  if(user===undefined)return <main className="startup"><Brand/><p role="status">Opening your workspace…</p></main>;
  if(!user)return <Login onLogin={setUser}/>;
  const label=groups.flatMap(g=>Array.from(g.links as readonly (readonly [string,string,unknown])[])).find(i=>i[0]===view)?.[1]??"Workspace";
  function content(){
    switch(view){
      case "":return <Dashboard/>;
      case "profile":return <ProfileView/>;
      case "memory":return <Memory/>;
      case "jobs":case "recommended":return id&&id!=="import"?<JobDetail id={id}/>:<Jobs recommended={view==="recommended"} importing={id==="import"}/>;
      case "resumes":return id?<ResumeDetail id={id}/>:<Resumes/>;
      case "queue":case "applications":case "interviews":case "mock":return id?<ApplicationDetail id={id} tab={tab??"overview"}/>:<Applications mode={view}/>;
      case "providers":return <Providers/>;
      case "automation":return <Automation/>;
      case "gaps":return <SkillGaps/>;
      case "activity":case "notifications":return <Records kind={view}/>;
      case "settings":return <Settings/>;
      default:return <Empty title="Page unavailable" href="/" action="Open overview"/>;
    }
  }
  return <div className="shell"><a href="#main" className="skip">Skip to content</a>
    {mobile&&<button type="button" className="scrim" aria-label="Dismiss navigation" onClick={()=>{restoreFocus.current=true;setMobile(false);}}/>}
    <aside className={"sidebar"+(mobile?" open":"")}><div className="side-brand"><Link href="/" aria-label="JobPilot overview"><Brand/></Link><button ref={closeBtnRef} type="button" className="mobile-only icon" aria-label="Close navigation" onClick={()=>{restoreFocus.current=true;setMobile(false);}}><X/></button></div>
      <nav aria-label="Workspace pages">{groups.map(group=><div className="nav-group" key={group.title}><h2>{group.title}</h2>{group.links.map(([key,title,Icon])=><Link href={"/"+key} key={key} aria-current={view===key?"page":undefined} className={view===key?"active":""}><Icon aria-hidden size={17}/>{title}</Link>)}</div>)}</nav>
      <div className="identity"><span className="avatar">{(user.name||"W").slice(0,1).toUpperCase()}</span><div><strong>{user.name||"Account"}</strong><small>Personal workspace</small></div><button type="button" className="icon" aria-label="Sign out" disabled={signout.busy} onClick={()=>void signout.run(async()=>{await api("/auth/logout","POST");setUser(null);})}><LogOut size={16}/></button></div>{signout.feedback}
    </aside>
    <div className="main-area"><header className="topbar"><button ref={openBtnRef} type="button" aria-label="Open navigation" aria-expanded={mobile} className="mobile-only icon" onClick={()=>setMobile(true)}><Menu size={22}/></button><span className="crumb"><Layers3 size={17}/>Workspace</span><ChevronRight size={14}/><strong>{label}</strong><div className="top-actions"><button type="button" className="icon" aria-label={dark?"Use light mode":"Use dark mode"} onClick={()=>{setDark(!dark);localStorage.setItem("jobpilot-theme",dark?"light":"dark");}}>{dark?<Sun size={18}/>:<Moon size={18}/>}</button><Link className="icon" href="/notifications" aria-label="Open notifications"><Bell size={18}/></Link></div></header>
    <main id="main" className="canvas" key={path}>{content()}</main></div></div>;
}
