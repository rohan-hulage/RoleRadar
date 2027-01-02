// Shapes returned by the API. They mirror src/roleradar/models.py, applications.py and api.py.

export interface Job {
  job_id: string;
  title: string;
  company: string;
  place: string | null;
  url: string | null;
  source: string;
  score: number;
  verdict: string;
  resume_name: string;
  matched: string[];
  gaps: string[];
  found_on: string;
  /** From an alert email or Adzuna, without the full description, so no score is shown. */
  partial: boolean;
  work_mode: string | null;
  /** What the job asks for, such as "5–8 years". */
  experience: string | null;
  /** Only if the posting states it. Otherwise see `pay`. */
  salary: string | null;
  posted_on: string | null;
  /** For a job alert, the day the email came, because alerts do not give the posting date. */
  emailed_on: string | null;
  near_you: boolean;
  can_fill: boolean;
  pay: PayReport | null;
  agent: "next" | "applying" | "yours";
  why_yours: string | null;
  form: FormLeft | null;
}
/** A form that stopped the agent, or that you opened and have not sent. */
export interface FormLeft {
  /** In Chrome, right now. */
  open: boolean;
  /** You opened it, and what you typed is saved. */
  started: boolean;
  questions: { text: string; options: string[]; kind: "text" | "long" | "choice" | "tick" }[];
  /** The page that shows the open form, if the agent runs on a computer without a screen. */
  window: string | null;
}
/** Pay reported on the web. Without an amount, nothing reliable was found. */
export interface PayReport {
  amount: string | null;
  about: string;
  quotes: { url: string; title: string; text: string }[];
  looked_on: string;
}
export interface JobsView {
  titles: string[];
  places: string[];
  /** The places you can choose for a search on other sites. */
  site_places: string[];
  has_resume: boolean;
  /** Resumes of which only the text was kept. Forms need the file. */
  missing_files: string[];
  your_years: number | null;
  only_places: boolean;
  /** It is not chosen yet if the agent may apply by itself. */
  is_new: boolean;
  applies_alone: boolean;
  applied_today: number;
  searches_alone: boolean;
  last_search: string | null;
  /** Null if searching by itself is turned off. */
  next_search: string | null;
  /** Newest first. */
  jobs: Job[];
}

/** A search on a job site, already filtered. */
export interface SiteLink {
  site: string;
  /** What it looks for, in words. */
  search: string;
  url: string;
  filters: string[];
}

export const STATES = ["applied", "interview", "offer", "rejected"] as const;
export type State = (typeof STATES)[number];
export interface Application {
  id: string;
  title: string | null;
  company: string;
  url: string | null;
  source: string | null;
  job_id: string | null;
  score: number | null;
  state: State;
  applied_by: "you" | "agent" | "email";
  applied_on: string | null;
  updated_on: string;
  follow_up_on: string | null;
  note: string;
  from_email: boolean;
  filled: Record<string, string>;
}

export interface Evidence {
  line_no: number;
  quote: string;
}
export interface ScorePart {
  name: string;
  status: "scored" | "unknown" | "not_applicable";
  points: number;
  max_points: number;
  note: string;
}
export interface ScoreCard {
  resume_name: string;
  score: number;
  verdict: string;
  coverage: number;
  parts: ScorePart[];
}
export interface ResumeEvidence {
  resume_name: string;
  matches: { requirement: { any_of: string[]; must_have: boolean; quote: string }; evidence: Evidence[] }[];
  years: { years: number | null; evidence: Evidence[] };
}
export interface JobView {
  match: Job;
  details: { location: string | null; work_mode: string | null };
  scores: ScoreCard[];
  evidence: ResumeEvidence[];
  recommendation: { resume_name: string; reason: string };
  warnings: string[];
  application: Application | null;
  closed: boolean;
  your_years: number | null;
}

export type Agent = "Job agent" | "Email agent";
export interface Run {
  run_id: string;
  kind: string;
  agent: Agent;
  title: string;
  status: "queued" | "running" | "done" | "failed";
  summary: string;
  job_id: string | null;
  started_at: string;
  finished_at: string | null;
  events: { at: string; step: string; detail: string; job: string | null }[];
  /** The page that shows the open form, if the agent runs on a computer without a screen. */
  window: string | null;
}
export const isActive = (run: Run) => run.status === "queued" || run.status === "running";

export const WORK_MODES = ["remote", "hybrid", "onsite"] as const;
export type Every = "hour" | "day" | "week" | "never";
export interface EmailView {
  state: "not set up" | "ready" | "connected";
  /** The inbox that is read, or the one the agent asks for. */
  address: string | null;
  ask: boolean;
  problem: string | null;
  /** How often job alert emails are read, and when they last were. */
  alerts_every: Every;
  last_alerts: string | null;
  /** The same for news about your applications. */
  last_checked: string | null;
  next_check: string | null;
}
export interface Settings {
  preferences: {
    titles: string[];
    locations: string[];
    work_modes: string[];
    min_salary: number | null;
    currency: string;
  };
  scoring: { weights: Record<string, number>; rules: Record<string, number> };
  jobs_per_search: number;
  search_every: Every;
  alerts_every: Every;
  updates_every: "week" | "never";
  /** Null until it is chosen. The agent then sends nothing. */
  apply_alone: boolean | null;
  ask_claude: boolean;
  apply_min_score: number;
  applications_per_day: number;
  pay_lookups: number;
}
export interface SettingsView {
  settings: Settings;
  resumes: { name: string; lines: number; has_file: boolean }[];
  from_resume: { titles: string[]; locations: string[]; skills: string[] };
  llm: string;
  looks_up_pay: boolean;
  /** Where the agent looks. It finds these by itself. */
  sources: { sites: string[]; companies: number; found: string[]; looked_up: number; alerts: string[] };
}
export interface AnswersView {
  details: Record<string, string | null>;
  saved: Record<string, string>;
}

/** Call the API. Failures become an Error with a message that can be shown as it is. */
export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  const isFile = body instanceof Blob;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body && !isFile ? { "Content-Type": "application/json" } : undefined,
      body: isFile ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("RoleRadar is not running. Start it with: roleradar start");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.detail ?? `The server had a problem (${response.status}).`);
  return data as T;
}
