import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { api, type AnswersView, isActive, type Job, type JobsView, type Run } from "../api";
import { EmailNews, EmailPermission } from "../email";
import { useAction, useApi, useStartRun } from "../hooks";
import { Button, buttonStyle, Empty, ErrorNote, Loading, Notice, Page, plural, Section, showDate, SourceLink } from "../ui";

export function Jobs() {
  const { data, error, reload } = useApi<JobsView>("/jobs");
  const runs = useApi<Run[]>("/runs", (list) => list.some(isActive));
  const search = useStartRun();
  const active = runs.data?.filter((run) => isActive(run) && ["search", "alerts", "apply"].includes(run.kind)) ?? [];
  const last = runs.data?.find((run) => run.kind === "search" && run.status === "done");
  return (
    <Page
      title="Jobs"
      actions={
        <Button kind="main" disabled={search.busy || !data?.has_resume} onClick={() => search.start("/search")}>
          Find new jobs
        </Button>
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
          {last && `Last search: ${showDate(last.started_at)}. `}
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
          {run.kind === "apply" ? "The agent is applying to jobs." : "The agent is looking for jobs."}{" "}
          <Link to={`/activity/${run.run_id}`} className="underline underline-offset-2">
            Watch it work
          </Link>
        </Notice>
      ))}
      {data && <Questions onAnswered={reload} />}
      {data && <List view={data} onChange={reload} />}
    </Page>
  );
}

const PAGE_SIZE = 25;
type Show = "all" | "yours" | "agent" | "near" | "remote";

function List({ view, onChange }: { view: JobsView; onChange: () => void }) {
  const { jobs } = view;
  const [text, setText] = useState("");
  const [show, setShow] = useState<Show>("all");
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
  const yours = jobs.filter(fits.yours).length;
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
          <option value="all">All jobs</option>
          <option value="yours">For you to apply to</option>
          <option value="agent">The agent will try</option>
          {view.places.length > 0 && <option value="near">In your city</option>}
          <option value="remote">Remote</option>
        </select>
        <span aria-live="polite" className="text-muted">
          {plural(shown.length, "job")}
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
      {job.posted_on && <Fact name="Posted">{showDate(job.posted_on)}</Fact>}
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
  const form = useStartRun();
  const action = useAction();
  const mark = (what: "applied" | "hide") =>
    action.run(async () => {
      await api("POST", `/jobs/${job.job_id}/${what}`);
      onChange();
    });
  const posting = job.url && /^https?:\/\//i.test(job.url) ? job.url : undefined;
  return (
    <div className="flex flex-col gap-2 sm:items-end">
      {job.agent === "yours" && job.can_fill && (
        <Button
          disabled={form.busy}
          title="Opens the form in Chrome with your details filled in. You press Submit."
          onClick={() => form.start(`/jobs/${job.job_id}/form`)}
        >
          Open filled-in form
        </Button>
      )}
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
      </div>
      <ErrorNote>{form.error ?? action.error}</ErrorNote>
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

/** All that stops the agent on some forms. An answer is used on every form that asks the same. */
function Questions({ onAnswered }: { onAnswered: () => void }) {
  const { data, reload } = useApi<AnswersView>("/answers");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const { busy, error, run } = useAction();
  if (!data?.asked.length) return null;
  return (
    <Section
      title={`Answer ${plural(data.asked.length, "question")} so the agent can apply`}
      note="Answer once. The agent uses it on every form that asks the same, and applies as soon as nothing is missing."
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          run(async () => {
            await api("PUT", "/answers", answers);
            setAnswers({});
            reload();
            onAnswered();
          });
        }}
      >
        {data.asked.map((question) => (
          <label key={question} className="block text-sm">
            <span className="mb-1.5 block font-medium wrap-anywhere">{question}</span>
            <input
              value={answers[question] ?? ""}
              onChange={(e) => setAnswers({ ...answers, [question]: e.target.value })}
              className="field"
            />
          </label>
        ))}
        <ErrorNote>{error}</ErrorNote>
        <Button kind="main" type="submit" disabled={busy || !Object.values(answers).some((text) => text.trim())}>
          Save answers
        </Button>
      </form>
    </Section>
  );
}
