export type Values = Record<string, unknown>;
export interface Match extends Values { score:number; label:string; }
export interface Job {id:number;title:string;company:string;description:string;url?:string;location?:string;skills?:string[];source?:string;match?:Match;created_at:string}
export interface Resume {id:number;job_id:number;profile_version:number;title?:string;text:string;approved:boolean;template?:string;created_at?:string}
export interface Question extends Values {question:string;category:string}
export interface Application {id:number;job:Job;status:string;resume:Resume;events:Values[];notes:string;cover_letter?:unknown;attempts?:Values[];interview?:{questions:Question[]};created_at:string;updated_at?:string;screening_answers?:unknown}
export interface Profile {version:number;data:Values}
export interface Overview {discovered:number;strong_matches:number;resumes:number;pending:number;total:number;interviews:number;rejections:number;offers:number;conversion:number}
export interface User {id:number;name:string}
export const pretty=(s:string)=>s.replaceAll("_"," ").replaceAll("-"," ").replace(/^\w/,c=>c.toUpperCase());
export const date=(value?:string)=> value && !Number.isNaN(Date.parse(value)) ? new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",year:"numeric"}).format(new Date(value)) : "—";
export function safeUrl(value:unknown):string|undefined {
  if (typeof value!=="string") return undefined;
  try {const parsed=new URL(value); if (["https:","http:"].includes(parsed.protocol) && !parsed.username && !parsed.password) return parsed.href;} catch {}
}
export const trackedStatuses=["applied","recruiter_contacted","interview_scheduled","interview_completed","assessment","rejected","offer_received","accepted","withdrawn"];
export function filterJobs(rows:Job[],query:string,recommended=false,sort="newest") {
  return rows.filter(row=>(!recommended || (row.match?.score??-1)>=65) && [row.title,row.company,row.location].join(" ").toLowerCase().includes(query.trim().toLowerCase())).sort((a,b)=>sort==="score" ? (b.match?.score??-1)-(a.match?.score??-1) : sort==="company" ? a.company.localeCompare(b.company) : Date.parse(b.created_at)-Date.parse(a.created_at));
}
