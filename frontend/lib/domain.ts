export type Values = Record<string, unknown>;
export interface Match extends Values { score: number; label: string; }
export interface Job { portal_source?: string; source_links?: {source:string;url:string}[]; is_closed?: boolean; job_revision?: number; feed_status?: string; posted_at?: string; last_seen_at?: string; description_is_excerpt?: boolean; id: number; title: string; company: string; description: string; url?: string; location?: string; skills?: string[]; source?: string; match?: Match; created_at: string }
export interface Resume {
  id: number;
  job_id: number;
  profile_version: number;
  title?: string;
  text: string;
  approved: boolean;
  template?: string;
  pages?: number;
  cover_letter?: string;
  changes?: string;
  validation?: Values & { valid?: boolean; unsupported?: string[]; errors?: string[] };
  keyword_coverage?: number | null;
  coverage_label?: string;
  created_at?: string;
}
export interface Question extends Values { question: string; category: string }
export interface InterviewPack {
  questions: Question[];
  pack_id?: string;
  study_plan?: string[];
  label?: string;
  language?: string;
  profile_version?: number;
  resume_id?: number;
}
export interface Application {
  id: number;
  job_id?: number;
  resume_id?: number;
  job: Job;
  status: string;
  resume: Resume;
  events: Values[];
  notes: string;
  evidence?: string | null;
  confirmation_source?: string;
  screening_review_required?: boolean;
  recruiter?: string | null;
  applied_at?: string | null;
  cover_letter?: string;
  attempts?: Values[];
  interview?: InterviewPack | null;
  interview_sessions?: Array<{pack_id:string;created_at:string;count:number;language?:string;profile_version?:number}>;
  created_at: string;
  updated_at?: string;
  screening_answers?: unknown;
}
export interface Profile { version: number; data: Values }
export interface Overview { discovered: number; strong_matches: number; resumes: number; pending: number; total: number; interviews: number; rejections: number; offers: number; conversion: number }
export interface User { id: number; name: string }
export interface ModelsInfo { models: string[]; ollama_model?: string; ollama_embedding_model?: string; available?: boolean; error?: string }
export const pretty = (s: string) => s.replaceAll("_", " ").replaceAll("-", " ").replace(/^\w/, c => c.toUpperCase());
export const date = (value?: string) => value && !Number.isNaN(Date.parse(value)) ? new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(new Date(value)) : "—";
export function safeUrl(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  try { const parsed = new URL(value); if (["https:", "http:"].includes(parsed.protocol) && !parsed.username && !parsed.password) return parsed.href; } catch {}
}
export const trackedStatuses = ["applied", "recruiter_contacted", "interview_scheduled", "interview_completed", "assessment", "rejected", "offer_received", "accepted", "withdrawn"];

const preSubmissionStatuses = ["manual_action_required", "submission_unverified", "submitting", "failed"];
const preSubmissionTargets = ["applied", "manual_action_required", "submission_unverified", "failed"];
const postSubmissionStatuses = ["recruiter_contacted", "interview_scheduled", "interview_completed", "assessment", "offer_received", "accepted", "rejected"];
const terminalStatuses = new Set(["withdrawn", "accepted", "rejected"]);

export function allowedStatusChoices(currentStatus: string): string[] {
  if (terminalStatuses.has(currentStatus)) return [];
  if (preSubmissionStatuses.includes(currentStatus)) {
    return [...preSubmissionTargets.filter(s => s !== currentStatus), "withdrawn"];
  }
  if (currentStatus === "applied" || postSubmissionStatuses.includes(currentStatus)) {
    return [
      ...postSubmissionStatuses.filter(s => s !== currentStatus && (s !== "accepted" || currentStatus === "offer_received")),
      "withdrawn",
    ];
  }
  return ["withdrawn"];
}

export function filterJobs(rows: Job[], query: string, recommended = false, sort = "newest", minScore = 65) {
  return rows.filter(row => (!recommended || (!row.is_closed && row.feed_status !== "not_seen" && (row.match?.score ?? -1) >= minScore && row.match?.label !== "Skip" && (minScore < 80 || row.match?.label !== "Review required"))) && [row.title, row.company, row.location, row.source, row.portal_source].join(" ").toLowerCase().includes(query.trim().toLowerCase())).sort((a, b) => sort === "score" ? (b.match?.score ?? -1) - (a.match?.score ?? -1) : sort === "company" ? a.company.localeCompare(b.company) : Date.parse(b.created_at) - Date.parse(a.created_at));
}
