import { type ReactNode, useEffect, useState } from "react";
import { Link } from "react-router";
import { api, isActive, type Job, type JobsView, type Run, type SiteLink } from "../api";
import { EmailNews, EmailPermission } from "../email";
import { useAction, useApi, useStartRun } from "../hooks";
import { Welcome } from "./Welcome";
import { Button, buttonStyle, Choices, daysSince, Empty, ErrorNote, Loading, Notice, Page, plural, showDate, showTime, SourceLink } from "../ui";

const WORKING: Record<string, string> = {
  search: "The job agent is looking for jobs.",
  sources: "The job agent is looking for new job sources.",
  "alert jobs": "The job agent is scoring the jobs from your alerts.",
  apply: "The job agent is applying to jobs.",
  alerts: "The email agent is reading your job alerts.",
};

export function Jobs() {
  const { data, error, reload } = useApi<JobsView>("/jobs", undefined, 60);
  const runs = useApi<Run[]>("/runs", (list) => list.some(isActive), 30);
  const search = useStartRun();
  const active = runs.data?.filter((run) => isActive(run) && run.kind in WORKING) ?? [];
  const finished = runs.data?.find((run) => !isActive(run))?.run_id;
  useEffect(() => {
    if (finished) reload(); // The agent may have found new jobs or applied to some.
  }, [finished, reload]);
  if (data?.is_new)
    return (
      <Page title="Welcome">
        <Welcome />
      </Page>
    );
  return (
    <Page
      title="Jobs"
      actions={
        data &&
        !data.searches_alone && (
          <Button kind="main" disabled={search.busy || !data.has_resume} onClick={() => search.start("/search")}>
            Find new jobs
          </Button>
        )
      }
    >
      <ErrorNote>{error ?? search.error}</ErrorNote>
      {!data && !error && <Loading />}
      {data && !data.has_resume && (
        <Notice>
          <Link to="/settings" className="underline underline-offset-2">
            Add your resume
          </Link>{" "}
          to start. The agent reads your job titles, city, experience and skills from it, finds jobs, and applies where it
          can.
        </Notice>
      )}
      {data && data.titles.length > 0 && (
        <p className="-mt-4 max-w-prose text-muted">
          {data.titles.join(", ")}
          {data.places.length > 0 &&
            ` in ${data.places.join(", ")}, ${data.only_places ? "" : "elsewhere in the country, "}or remote`}.{" "}
          {data.last_search && `Last checked: ${showTime(data.last_search)}. `}
          {data.next_search && new Date(data.next_search) > new Date() && `Next check: ${showTime(data.next_search)}. `}
          <Link to="/settings" className="text-accent underline underline-offset-2">
            Change
          </Link>
        </p>
      )}
      <EmailNews />
      <EmailPermission />
      {data?.missing_files.map((name) => (
        <Notice key={name}>
          Forms need your resume file, but only the text of {name} was kept. The agent cannot apply or fill in forms for{" "}
          {plural(data.jobs.filter((job) => job.resume_name === name).length, "job")} matched to it.{" "}
          <Link to="/settings" className="underline underline-offset-2">
            Add the file again, or remove it
          </Link>
          .
        </Notice>
      ))}
      {active.map((run) => (
        <Notice key={run.run_id}>
          {WORKING[run.kind]}{" "}
          <Link to={`/activity/${run.run_id}`} className="underline underline-offset-2">
            Watch it work
          </Link>
        </Notice>
      ))}
      {data && data.titles.length > 0 && data.places.length > 0 && <OtherSites titles={data.titles} places={data.site_places} />}
      {data && <List view={data} onChange={reload} />}
    </Page>
  );
}

/** Sites that the agent may not search. A click opens their own search, already filtered. */
function OtherSites({ titles, places }: { titles: string[]; places: string[] }) {
  const [chosenTitles, setTitles] = useState(titles.slice(0, 1));
  const [chosenPlaces, setPlaces] = useState(places.slice(0, 1));
  const [open, setOpen] = useState<string>();
  const roles = titles.filter((title) => chosenTitles.includes(title)); // Settings may have changed since.
  const where = places.filter((place) => chosenPlaces.includes(place));
  const ready = roles.length > 0 && where.length > 0;
  const query = new URLSearchParams([...roles.map((title) => ["title", title]), ...where.map((place) => ["place", place])]);
  const links = useApi<SiteLink[]>(ready ? `/site-links?${query}` : null);
  const sites = Object.entries(Object.groupBy(links.data ?? [], ({ site }) => site)) as [string, SiteLink[]][];
  const list = sites.find(([site, searches]) => site === open && searches.length > 1);
  const byYears = sites.filter(([, [first]]) => first?.filters.some((text) => text.includes("experience"))).map(([site]) => site);
  return (
    <section aria-labelledby="other-sites" className="space-y-3 rounded-lg border border-line bg-surface px-5 py-4 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="other-sites" className="text-base font-semibold">
          Search other sites
        </h2>
        <Choices name="Roles" all="All roles" options={titles} chosen={roles} onChange={setTitles} />
        <Choices name="Places" all="All places" options={places} whole="India" chosen={where} onChange={setPlaces} />
      </div>
      <ErrorNote>{links.error}</ErrorNote>
      {!ready && <p>Choose at least one role and one place.</p>}
      <ul className="flex flex-wrap gap-3">
        {sites.map(([site, searches]) => (
          <li key={site}>
            {searches.length === 1 ? (
              <SearchLink link={searches[0]!}>{site}</SearchLink>
            ) : (
              <Button aria-expanded={list?.[0] === site} onClick={() => setOpen(open === site ? undefined : site)}>
                {site}: {searches.length} searches
              </Button>
            )}
          </li>
        ))}
      </ul>
      {list && (
        <div className="space-y-3 border-t border-line pt-3">
          <h3 className="font-medium">Open on {list[0]}</h3>
          <ul className="-mx-1 flex max-h-72 flex-wrap gap-2 overflow-y-auto p-1">
            {list[1].map((link) => (
              <li key={link.search}>
                <SearchLink link={link}>{link.search}</SearchLink>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-muted">
        The agent may not search these sites, so they open in your browser, filtered by role and place.
        {byYears.length > 0 && ` ${byYears.join(" and ")} also ${byYears.length > 1 ? "use" : "uses"} your experience.`}
        {sites.some(([, searches]) => searches.length > 1) && " Some sites cannot take all your places in one link, so they get more."}
      </p>
    </section>
  );
}

function SearchLink({ link, children }: { link: SiteLink; children: string }) {
  return (
    <a href={link.url} target="_blank" rel="noopener noreferrer" title={`Filtered by ${link.filters.join(", ")}`} className={buttonStyle()}>
      {children}
    </a>
  );
}

const PAGE_SIZE = 25;
type Show = "all" | "yours" | "agent" | "near" | "remote";

const better = (a: Job, b: Job) => Number(a.partial) - Number(b.partial) || b.score - a.score;
/** The jobs come newest first, and jobs that are equal here stay in that order. */
const ORDERS = {
  forms: { name: "Forms to finish first", compare: (a: Job, b: Job) => place(a) - place(b) },
  new: { name: "Newest first", compare: () => 0 },
  best: { name: "Best match first", compare: better },
};
type Order = keyof typeof ORDERS;
const ORDER_KEY = "jobs-order";

function savedOrder(): Order {
  const saved = localStorage.getItem(ORDER_KEY);
  return saved && saved in ORDERS ? (saved as Order) : "forms";
}

/** Forms that wait for you come first: open or started ones, those that stopped the agent, and those it can fill in. */
function place(job: Job) {
  if (job.form) return job.form.open ? 0 : job.form.started ? 1 : 2;
  return job.agent === "yours" && job.can_fill ? 3 : 4;
}

function List({ view, onChange }: { view: JobsView; onChange: () => void }) {
  const { jobs } = view;
  const [text, setText] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [order, setOrder] = useState(savedOrder);
  const [limit, setLimit] = useState(PAGE_SIZE);
  const wanted = text.trim().toLowerCase();
  const isRemote = (job: Job) => job.work_mode === "remote" || /remote/i.test(job.place ?? "");
  const fits: Record<Show, (job: Job) => boolean> = {
    all: () => true,
    yours: (job) => job.agent === "yours",
    agent: (job) => job.agent !== "yours",
    near: (job) => job.near_you,
    remote: isRemote,
  };
  const shown = jobs.filter(
    (job) =>
      fits[show](job) &&
      `${job.title} ${job.company} ${job.place ?? ""} ${job.matched.join(" ")}`.toLowerCase().includes(wanted),
  );
  shown.sort(ORDERS[order].compare);
  const count = (which: Show) => jobs.filter(fits[which]).length;
  const yours = count("yours");
  return (
    <section aria-label="Jobs" className="rounded-lg border border-line bg-surface">
      {jobs.length > 0 && (
        <p className="border-b border-line px-5 py-4">
          <strong className="font-semibold">{plural(yours, "job")} for you to apply to.</strong>{" "}
          <span className="text-muted">
            {jobs.length > yours && `The agent will try ${jobs.length - yours} more. `}
            It applied to {view.applied_today} today.{" "}
          </span>
          <Link to="/applications" className="text-accent underline underline-offset-2">
            See applied jobs
          </Link>
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-4 text-sm">
        <input
          type="search"
          aria-label="Search these jobs"
          placeholder="Title, company, city or skill"
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="field sm:w-64"
        />
        <select aria-label="Show" value={show} onChange={(e) => setShow(e.target.value as Show)} className="field w-auto">
          <option value="all">All jobs ({jobs.length})</option>
          <option value="yours">For you to apply to ({yours})</option>
          <option value="agent">The agent will try ({jobs.length - yours})</option>
          {view.places.length > 0 && (
            <option value="near">
              {view.places.length > 1 ? "In your cities" : "In your city"} ({count("near")})
            </option>
          )}
          <option value="remote">Remote ({count("remote")})</option>
        </select>
        <select
          aria-label="Order"
          value={order}
          onChange={(e) => {
            setOrder(e.target.value as Order);
            localStorage.setItem(ORDER_KEY, e.target.value);
          }}
          className="field w-auto"
        >
          {Object.entries(ORDERS).map(([value, { name }]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </select>
        <span aria-live="polite" className="text-muted">
          {plural(shown.length, "job")}
          {order === "best" && shown.some((job) => job.partial) && ". Jobs without a score come last."}
        </span>
      </div>
      {!shown.length && (
        <div className="p-5">
          <Empty>{jobs.length ? "No jobs match. Change the filter." : "No jobs yet that fit your titles, places and experience."}</Empty>
        </div>
      )}
      <ul className="divide-y divide-line px-5">
        {shown.slice(0, limit).map((job) => (
          <Card key={job.job_id} job={job} view={view} onChange={onChange} />
        ))}
      </ul>
      {shown.length > limit && (
        <div className="border-t border-line p-3 text-center">
          <Button onClick={() => setLimit(limit + PAGE_SIZE)}>Show more ({shown.length - limit} left)</Button>
        </div>
      )}
    </section>
  );
}

function Card({ job, view, onChange }: { job: Job; view: JobsView; onChange: () => void }) {
  return (
    <li className="grid gap-x-4 gap-y-3 py-5 sm:grid-cols-[3rem_1fr_auto]">
      <span className="text-lg font-semibold tabular-nums sm:text-right">
        {job.partial ? (
          <span className="text-sm font-normal text-muted" title="The full description was not given, so there is no score.">
            No score
          </span>
        ) : (
          <>
            {Math.round(job.score)}
            <span className="text-sm font-normal text-muted sm:hidden"> out of 100</span>
          </>
        )}
      </span>
      <div className="min-w-0 space-y-2">
        <div>
          <Link to={`/jobs/${job.job_id}`} className="font-medium underline-offset-2 hover:underline wrap-anywhere">
            {job.title}
          </Link>
          <p className="text-sm text-muted wrap-anywhere">
            <span className="text-ink">{job.company}</span> · <SourceLink source={job.source} url={job.url} />
          </p>
        </div>
        <Facts job={job} yourYears={view.your_years} />
        <p className="text-sm wrap-anywhere">
          {job.agent === "applying"
            ? "The agent is applying now."
            : job.why_yours ?? "The agent will try this one."}
        </p>
        <FormQuestions job={job} onSaved={onChange} />
      </div>
      <JobActions job={job} onChange={onChange} />
    </li>
  );
}

/** What you need to know before you apply. */
export function Facts({ job, yourYears }: { job: Job; yourYears: number | null }) {
  const mode = job.work_mode && !job.place?.toLowerCase().includes(job.work_mode) ? job.work_mode : null;
  return (
    <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[6rem_1fr]">
      <Fact name="Experience">
        {job.experience ?? "Not stated"}
        {yourYears !== null && <span className="text-muted"> (you have {yourYears})</span>}
      </Fact>
      <Fact name="Salary">
        <Pay job={job} />
      </Fact>
      <Fact name="Place">
        {[job.place ?? "Not stated", mode].filter(Boolean).join(", ")}
        {job.near_you && <span className="text-muted"> (your city)</span>}
      </Fact>
      <Fact name="Posted">
        <Posted job={job} />
      </Fact>
      {job.matched.length > 0 && <Fact name="You have">{job.matched.slice(0, 6).join(", ")}</Fact>}
      {job.gaps.length > 0 && <Fact name="Missing">{job.gaps.slice(0, 5).join(", ")}</Fact>}
    </dl>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex gap-x-2 sm:contents">
      <dt className="w-24 shrink-0 text-muted sm:w-auto">{name}</dt>
      <dd className="min-w-0 wrap-anywhere">{children}</dd>
    </div>
  );
}

function Posted({ job }: { job: Job }) {
  if (job.posted_on) {
    const days = daysSince(job.posted_on);
    const ago = days <= 0 ? "Today" : days === 1 ? "Yesterday" : `${days} days ago`;
    return (
      <>
        {job.source === "Foundit" && "About "}
        {job.source === "Foundit" ? ago.toLowerCase() : ago} <span className="text-muted">({showDate(job.posted_on)})</span>
      </>
    );
  }
  return (
    <>
      Not stated{" "}
      <span className="text-muted">
        ({job.emailed_on ? `in an alert email of ${showDate(job.emailed_on)}` : `found on ${showDate(job.found_on)}`})
      </span>
    </>
  );
}

function Pay({ job }: { job: Job }) {
  if (job.salary) return <>{job.salary} (in the posting)</>;
  const source = job.pay?.quotes[0];
  if (!job.pay?.amount || !source) return <>{job.pay ? "Not in the posting, and no reliable figure on the web" : "Not in the posting. Not looked up yet."}</>;
  return (
    <>
      {job.pay.amount}{" "}
      <span className="text-muted">
        (estimate: {job.pay.about}{" "}
        <a href={source.url} target="_blank" rel="noopener" className="text-accent underline underline-offset-2">
          {new URL(source.url).hostname.replace(/^www\./, "")}
        </a>
        )
      </span>
    </>
  );
}

/** Open the form or the posting, and say when you are done with a job. */
export function JobActions({ job, onChange }: { job: Job; onChange: () => void }) {
  const action = useAction();
  const mark = (what: "applied" | "hide" | "closed") =>
    action.run(async () => {
      await api("POST", `/jobs/${job.job_id}/${what}`);
      onChange();
    });
  const posting = job.url && /^https?:\/\//i.test(job.url) ? job.url : undefined;
  return (
    <div className="flex flex-col gap-2 sm:items-end">
      <FormButton job={job} />
      {job.agent === "yours" && !job.can_fill && posting && (
        <a href={posting} target="_blank" rel="noopener" className={buttonStyle()}>
          Open to apply
        </a>
      )}
      <div className="flex flex-wrap gap-x-4 text-sm sm:justify-end">
        <TextButton disabled={action.busy} onClick={() => mark("applied")} label={`I applied to ${job.title}`}>
          I applied
        </TextButton>
        <TextButton disabled={action.busy} onClick={() => mark("hide")} label={`Hide ${job.title}`}>
          Not for me
        </TextButton>
        <TextButton disabled={action.busy} onClick={() => mark("closed")} label={`${job.title} is closed`}>
          It’s closed
        </TextButton>
      </div>
      <ErrorNote>{action.error}</ErrorNote>
    </div>
  );
}

function TextButton(props: { label: string; disabled: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      aria-label={props.label}
      disabled={props.disabled}
      onClick={props.onClick}
      className="py-1 text-muted underline underline-offset-2 hover:text-ink disabled:opacity-50"
    >
      {props.children}
    </button>
  );
}

/** To the open form, if the agent runs on a computer without a screen. Otherwise its Chrome window is in front of you. */
export function FormLink({ to }: { to: string }) {
  return (
    <a href={to} target="_blank" rel="noopener" className={buttonStyle("main")}>
      Go to the form
    </a>
  );
}

function FormButton({ job }: { job: Job }) {
  const form = useStartRun();
  if (job.form?.window) return <FormLink to={job.form.window} />;
  if (job.agent !== "yours" || !job.can_fill || job.form?.open) return null;
  return (
    <div className="space-y-2">
      <Button
        disabled={form.busy}
        aria-label={`${job.form?.started ? "Continue" : "Open"} the form for ${job.title}`}
        title="Opens the form in Chrome with your resume attached and your answers filled in. You press Submit."
        onClick={() => form.start(`/jobs/${job.job_id}/form`)}
      >
        {job.form?.started ? "Continue form" : "Open filled-in form"}
      </Button>
      <ErrorNote>{form.error}</ErrorNote>
    </div>
  );
}

/** What the form of one job still needs, to answer here instead of in Chrome. */
export function FormQuestions({ job, onSaved }: { job: Job; onSaved: () => void }) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const { busy, error, run } = useAction();
  const questions = job.form?.questions ?? [];
  if (!questions.length) return null;
  const left = `${plural(questions.length, "question")} left`;
  if (job.form?.open) return <p className="text-sm">{left}. Answer in the {job.form.window ? "form" : "Chrome window"}.</p>;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-accent underline underline-offset-2">{left}. Answer here</summary>
      <form
        className="mt-3 max-w-prose space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          run(async () => {
            await api("PUT", `/jobs/${job.job_id}/answers`, answers);
            setAnswers({});
            onSaved();
          });
        }}
      >
        <p className="text-muted">
          You can answer some now and the rest later. Short answers are also used on other forms that ask the same.
        </p>
        {questions.map(({ text, options, kind }) => {
          const box = {
            value: answers[text] ?? "",
            onChange: (e: { target: { value: string } }) => setAnswers({ ...answers, [text]: e.target.value }),
            className: "field",
          };
          return (
            <label key={text} className="block">
              <span className="mb-1.5 block font-medium wrap-anywhere">{text}</span>
              {options.length ? (
                <select {...box}>
                  <option value="">Choose…</option>
                  {options.map((option) => (
                    <option key={option}>{option}</option>
                  ))}
                </select>
              ) : kind === "long" ? (
                <textarea rows={4} {...box} />
              ) : (
                <input {...box} />
              )}
            </label>
          );
        })}
        <ErrorNote>{error}</ErrorNote>
        <Button kind="main" type="submit" disabled={busy || !Object.values(answers).some((text) => text.trim())}>
          Save answers
        </Button>
      </form>
    </details>
  );
}
